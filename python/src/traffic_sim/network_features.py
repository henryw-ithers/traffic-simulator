"""Road-network features for the Volume Model's examples (issue #20).

From the staged Centreline's surface roads (``NETWORK_CODES``):

- **Through-route strength.** ``strokes`` joins segments into strokes ("natural
  roads"): at each intersection, segment ends are paired best first by the
  smallest deflection from straight on, up to ``MAX_DEFLECTION_DEG``, whatever
  the street names (the every-best-fit rule of Jiang, Zhao and Yin,
  "Self-organized natural roads for predicting traffic flow: a sensitivity
  study", J. Stat. Mech. (2008) P07008, doi:10.1088/1742-5468/2008/07/P07008,
  after Thomson and Richardson's "good continuation" strokes, 1999). Two
  additions for Toronto: at an intersection with only two road ends the road
  always continues (a bend with no side street), and ends left unpaired
  either side of a segment shorter than ``JOG_M`` are paired as if they met at
  one point (Dovercourt Rd jogs into Oakwood Ave across Davenport Rd). Then a
  merge: an end still unpaired at a junction of three or more ends merges into
  the stroke of the straightest other end there, if within ``MERGE_DEG``, even
  one already paired (westbound Dupont St becomes Dundas St W, which runs
  straight through). A stroke's length is its own plus that of every stroke it
  merges into; the strokes merged into keep their own length.
  Last, the continuations file (``reference/continuations.yaml``) forces known
  through movements the geometry gets wrong, after the geometric pairing.
  ``through_route_km`` is the longest stroke at an intersection and
  ``crossing_route_km`` the second longest. ``betweenness`` is the
  length-weighted betweenness centrality of the intersection, estimated from
  ``BETWEENNESS_SOURCES`` seeded source intersections.
- **Same-street neighbours.** ``street_neighbours`` walks out of each counted
  intersection's legs along the leg's street (segments with the same name) and
  lists the counted intersections it reaches within ``NEIGHBOUR_MAX_KM``.

Both use today's Centreline: the network is close to static over the count
history, but a large rebuild can change connectivity.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from heapq import heappop, heappush
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from traffic_sim.compass import leg_per_side, side
from traffic_sim.marts import projected
from traffic_sim.raw import BuildError

if TYPE_CHECKING:
    import networkx as nx

NETWORK_CODES = (
    "road_class_code BETWEEN 201200 AND 201899 AND road_class_code % 100 = 0"
    " AND road_class_code <> 201700"
)
"""Surface roads: arterials to locals, less laneways, and no expressways or
ramps (a ramp would join a street's stroke to an expressway's)."""

EXPRESSWAY_CODES = "road_class_code IN (201100, 201101)"
"""Expressways and expressway ramps. Arterial ramps (201201 and the like) join
surface roads to each other, so they aren't expressway access."""

LOOK_AHEAD_M = 20.0  # a segment's direction at an end: towards the point this far in
JOG_M = 80.0
MAX_DEFLECTION_DEG = 45.0
MERGE_DEG = 60.0
BETWEENNESS_SOURCES = 1000  # of about 32,600; about 0.15 s each
BETWEENNESS_SEED = 20261205
NEIGHBOUR_MAX_KM = 2.0


class Continuation(BaseModel):
    """A known through movement: ``from_street`` carries on as ``to_street`` at
    the intersection, whatever the geometry says."""

    model_config = ConfigDict(extra="forbid")

    from_street: str = Field(min_length=1)
    to_street: str = Field(min_length=1)
    centreline_intersection_id: int
    source: str = Field(min_length=1)


def load_continuations(path: Path) -> list[Continuation]:
    """Read the continuations file; raise BuildError naming the problem."""
    try:
        return TypeAdapter(list[Continuation]).validate_python(
            yaml.safe_load(Path(path).read_text("utf-8")) or []
        )
    except (OSError, ValidationError) as error:
        raise BuildError(f"{path}: invalid continuations file: {error}") from error


def segment_ends(
    con: duckdb.DuckDBPyConnection, segments: str, roads: str = NETWORK_CODES
) -> pd.DataFrame:
    """One row per segment matching ``roads`` (network segments by default): its
    ends ``a`` and ``b``, name, one-way code, length in metres and the bearing
    (degrees clockwise from north) leaving each end."""
    return con.sql(f"""
        WITH s AS (
            SELECT centreline_segment_id AS segment, street_name, oneway_dir_code,
                from_intersection_id AS a, to_intersection_id AS b,
                ST_LineMerge({projected("geometry")}) AS g
            FROM {segments}
            WHERE {roads} AND from_intersection_id IS NOT NULL
                AND to_intersection_id IS NOT NULL
        ), m AS (SELECT *, ST_Length(g) AS length_m FROM s WHERE ST_Length(g) > 0)
        SELECT segment, street_name, oneway_dir_code, a, b, length_m,
            degrees(ST_Azimuth(ST_StartPoint(g),
                ST_LineInterpolatePoint(g, least(1, {LOOK_AHEAD_M} / length_m))))
                AS a_bearing,
            degrees(ST_Azimuth(ST_EndPoint(g),
                ST_LineInterpolatePoint(g, greatest(0, 1 - {LOOK_AHEAD_M} / length_m))))
                AS b_bearing
        FROM m ORDER BY segment
        """).df()


class _UnionFind(dict):
    def find(self, x: int) -> int:
        while (parent := self.get(x, x)) != x:
            self[x] = self.get(parent, parent)
            x = parent
        return x

    def union(self, x: int, y: int) -> None:
        self[self.find(x)] = self.find(y)


def _deflection(b1: float, b2: float) -> float:
    """0 when two ends leaving the same point run straight on from each other."""
    turn = abs(b1 - b2) % 360
    return 180 - min(turn, 360 - turn)


Ends = tuple[int, int]  # (segment, intersection): a segment's end


def pair_ends(
    ends: pd.DataFrame, continuations: Sequence[Continuation] = ()
) -> tuple[dict[Ends, Ends], dict[int, list[tuple[int, float]]]]:
    """Strokes' pairing: each paired end's partner (at the same intersection,
    or across a jog), and each intersection's ``(segment, bearing)`` ends.

    Each of ``continuations`` forces its pair after the geometric pairing,
    releasing whatever its two ends were paired with. Raises BuildError if a
    continuation's streets don't both meet at its intersection.
    """
    rows = list(ends.itertuples(index=False))
    leaving = defaultdict(list)  # intersection -> [(segment, bearing)]
    name = dict(zip(ends.segment, ends.street_name, strict=True))
    for r in rows:
        if r.a != r.b:  # a loop continues nothing
            leaving[r.a].append((r.segment, r.a_bearing))
            leaving[r.b].append((r.segment, r.b_bearing))
    partner: dict[tuple[int, int], tuple[int, int]] = {}  # (segment, node) ends

    def pair(e1: tuple[int, int], e2: tuple[int, int]) -> None:
        for e in (e1, e2):
            if e in partner:  # release the old pair
                del partner[partner.pop(e)]
        partner[e1], partner[e2] = e2, e1

    def join_best(candidates: list[tuple[float, int, int, int, int]]) -> None:
        for _, s1, n1, s2, n2 in sorted(candidates):
            if (s1, n1) not in partner and (s2, n2) not in partner:
                pair((s1, n1), (s2, n2))

    for node, ends_here in leaving.items():
        limit = 180.0 if len(ends_here) == 2 else MAX_DEFLECTION_DEG
        join_best([
            (d, s1, node, s2, node)
            for i, (s1, b1) in enumerate(ends_here)
            for s2, b2 in ends_here[i + 1 :]
            if s1 != s2 and (d := _deflection(b1, b2)) <= limit
        ])  # fmt: skip
    for c in continuations:
        node = c.centreline_intersection_id
        options = [
            (_deflection(b1, b2), s1, s2)
            for s1, b1 in leaving.get(node, [])
            if name[s1] == c.from_street
            for s2, b2 in leaving[node]
            if name[s2] == c.to_street and s2 != s1
        ]
        if not options:
            raise BuildError(
                f"continuation {c.from_street} -> {c.to_street}: the streets "
                f"don't both meet at intersection {node}"
            )
        _, s1, s2 = min(options)  # the straightest, where a street has two ends
        pair((s1, node), (s2, node))
    # A jog: two ends left over either side of a short connecting segment
    # continue each other as if they met at one point.
    join_best([
        (d, s1, r.a, s2, r.b)
        for r in rows if r.length_m < JOG_M and r.a != r.b
        for s1, b1 in leaving[r.a] if s1 != r.segment and (s1, r.a) not in partner
        for s2, b2 in leaving[r.b] if s2 not in (r.segment, s1)
        and (s2, r.b) not in partner
        and (d := _deflection(b1, b2)) <= MAX_DEFLECTION_DEG
    ])  # fmt: skip
    return partner, leaving


def strokes(
    ends: pd.DataFrame, continuations: Sequence[Continuation] = ()
) -> tuple[dict[int, int], pd.Series, dict[int, set[int]]]:
    """Join segments into strokes (``pair_ends``): each segment's stroke ID,
    each stroke's length in km (merges included), and the strokes each stroke
    merges into."""
    rows = list(ends.itertuples(index=False))
    partner, leaving = pair_ends(ends, continuations)
    joined = _UnionFind()
    for (s1, _), (s2, _) in partner.items():
        joined.union(s1, s2)
    stroke = {r.segment: joined.find(r.segment) for r in rows}
    merges: dict[int, set[int]] = defaultdict(set)
    for node, ends_here in leaving.items():
        for s1, b1 in ends_here:
            if len(ends_here) < 3 or (s1, node) in partner:
                continue
            d, s2 = min((_deflection(b1, b2), s2) for s2, b2 in ends_here if s2 != s1)
            if d <= MERGE_DEG and stroke[s2] != stroke[s1]:
                merges[stroke[s1]].add(stroke[s2])
    own = ends.groupby(ends.segment.map(stroke)).length_m.sum() / 1000
    length = own + pd.Series(
        {s: sum(own[t] for t in into) for s, into in merges.items()}, dtype=float
    ).reindex(own.index, fill_value=0.0)
    return stroke, length, dict(merges)


def road_graph(ends: pd.DataFrame) -> nx.Graph:
    """The network as an undirected graph of intersections, edges weighted by
    ``length`` in metres."""
    import networkx as nx  # the data extra; only examples needs it

    graph = nx.Graph()
    for r in ends.sort_values("length_m", ascending=False).itertuples(index=False):
        if r.a != r.b:  # shortest parallel segment wins
            graph.add_edge(r.a, r.b, length=r.length_m)
    return graph


def expressway_access(
    con: duckdb.DuckDBPyConnection, segments: str, ends: pd.DataFrame
) -> pd.DataFrame:
    """``centreline_intersection_id`` and ``expressway_ramp_km`` for every
    network intersection that can reach an expressway access point by road.

    An access point is a network intersection where an expressway ramp or an
    expressway itself meets a surface road (Allen Rd meets Eglinton Ave without a
    ramp). The distance is the shortest path along surface roads, never along an
    expressway.
    """
    import networkx as nx

    access = {node for (node,) in con.execute(f"""
            SELECT DISTINCT unnest([from_intersection_id, to_intersection_id])
            FROM {segments} WHERE {EXPRESSWAY_CODES}
            """).fetchall()}
    graph = road_graph(ends)
    sources = access & set(graph.nodes)
    metres = (
        nx.multi_source_dijkstra_path_length(graph, sources, weight="length")
        if sources
        else {}
    )
    return pd.DataFrame(
        [(node, m / 1000) for node, m in metres.items()],
        columns=["centreline_intersection_id", "expressway_ramp_km"],
    )


def through_routes(
    ends: pd.DataFrame, continuations: Sequence[Continuation] = ()
) -> pd.DataFrame:
    """``centreline_intersection_id``, ``through_route_km``,
    ``crossing_route_km`` and ``betweenness`` for every network intersection."""
    import networkx as nx  # the data extra; only examples needs it

    stroke, length, _ = strokes(ends, continuations)
    at = defaultdict(set)
    for r in ends.itertuples(index=False):
        at[r.a].add(stroke[r.segment])
        at[r.b].add(stroke[r.segment])
    graph = road_graph(ends)
    betweenness = nx.betweenness_centrality(
        graph,
        k=min(BETWEENNESS_SOURCES, graph.number_of_nodes()),
        weight="length",
        seed=BETWEENNESS_SEED,
    )
    out = []
    for node, here in at.items():
        lengths = sorted((length[s] for s in here), reverse=True)
        out.append(
            (node, lengths[0], lengths[1] if len(lengths) > 1 else None,
             betweenness.get(node, 0.0))
        )  # fmt: skip
    return pd.DataFrame(
        out,
        columns=[
            "centreline_intersection_id",
            "through_route_km",
            "crossing_route_km",
            "betweenness",
        ],
    )


def one_way_legs(ends: pd.DataFrame) -> pd.DataFrame:
    """Each intersection's leg on each side as ``two_way``, or one-way
    ``towards`` or ``away`` from the intersection (from the Centreline's
    ``oneway_dir_code``: 1 runs from ``a`` to ``b``, -1 from ``b`` to ``a``)."""
    legs = defaultdict(list)  # intersection -> [(bearing, one-way)]
    for r in ends.itertuples(index=False):
        if r.a == r.b:
            continue
        code = 0 if pd.isna(r.oneway_dir_code) else r.oneway_dir_code
        legs[r.a].append((r.a_bearing, {0: "two_way", 1: "away"}.get(code, "towards")))
        legs[r.b].append((r.b_bearing, {0: "two_way", 1: "towards"}.get(code, "away")))
    return pd.DataFrame(
        [
            (node, leg_side, here[i][1])
            for node, here in legs.items()
            for leg_side, i in leg_per_side([b for b, _ in here]).items()
        ],
        columns=["centreline_intersection_id", "side", "one_way"],
    )


def street_neighbours(
    ends: pd.DataFrame, starts: set[int], neighbours: set[int]
) -> pd.DataFrame:
    """``neighbours`` along the same street from each of ``starts``.

    One row per (``centreline_intersection_id``, ``side``, ``neighbour_id``):
    walking out of the intersection's ``side`` leg along segments with that
    leg's street name, ``neighbour_id`` is reached after ``distance_km``,
    arriving on its ``neighbour_side`` leg. When two legs are on one side, the
    leg nearer the side's compass axis is walked.
    """
    # intersection -> [(name, other end, km, bearing here, bearing at other end)]
    legs = defaultdict(list)
    for r in ends.itertuples(index=False):
        if pd.isna(r.street_name) or r.a == r.b:
            continue
        km = r.length_m / 1000
        legs[r.a].append((r.street_name, r.b, km, r.a_bearing, r.b_bearing))
        legs[r.b].append((r.street_name, r.a, km, r.b_bearing, r.a_bearing))
    out = []
    for start in sorted(starts & legs.keys()):
        bearings = [bearing for _, _, _, bearing, _ in legs[start]]
        for leg_side, i in leg_per_side(bearings).items():
            name, first, km, _, arriving = legs[start][i]
            queue = [(km, first, arriving)]
            seen = {start}
            while queue:
                dist, node, arriving = heappop(queue)
                if node in seen:
                    continue
                seen.add(node)
                if node in neighbours:
                    out.append((start, leg_side, node, side(arriving), dist))
                for n, other, step, _, other_bearing in legs[node]:
                    near = dist + step <= NEIGHBOUR_MAX_KM
                    if n == name and other not in seen and near:
                        heappush(queue, (dist + step, other, other_bearing))
    return pd.DataFrame(
        out,
        columns=[
            "centreline_intersection_id",
            "side",
            "neighbour_id",
            "neighbour_side",
            "distance_km",
        ],
    )


def street_blocks(ends: pd.DataFrame, starts: set[int], max_km: float) -> pd.DataFrame:
    """The blocks (segments) along the same street from each of ``starts``.

    One row per (``centreline_intersection_id``, ``side``, ``segment``):
    walking out of the intersection's ``side`` leg along segments with that
    leg's street name, the block's near end is ``distance_km`` away (0 for the
    leg itself, at most ``max_km``), and travelling along it back towards the
    intersection heads ``bearing_towards``. Sides are ``street_neighbours``'.
    """
    # intersection -> [(name, other end, km, bearing here, towards here, segment)]
    legs = defaultdict(list)
    for r in ends.itertuples(index=False):
        if r.a == r.b:
            continue
        km = r.length_m / 1000
        a_to_b = _mean_bearing(r.a_bearing, r.b_bearing + 180)
        legs[r.a].append((r.street_name, r.b, km, r.a_bearing, a_to_b + 180, r.segment))
        legs[r.b].append((r.street_name, r.a, km, r.b_bearing, a_to_b, r.segment))
    out = []
    for start in sorted(starts & legs.keys()):
        for leg_side, i in leg_per_side([leg[3] for leg in legs[start]]).items():
            name, first, km, _, towards, segment = legs[start][i]
            out.append((start, leg_side, segment, 0.0, towards % 360))
            if pd.isna(name):
                continue
            queue = [(km, first)]
            seen = {start}
            walked = {segment}
            while queue:
                dist, node = heappop(queue)
                if node in seen or dist > max_km:
                    continue
                seen.add(node)
                for n, other, step, _, towards, segment in legs[node]:
                    if n != name or segment in walked or other == start:
                        continue
                    walked.add(segment)
                    out.append((start, leg_side, segment, dist, towards % 360))
                    heappush(queue, (dist + step, other))
    return pd.DataFrame(
        out,
        columns=[
            "centreline_intersection_id",
            "side",
            "segment",
            "distance_km",
            "bearing_towards",
        ],
    )


def _mean_bearing(b1: float, b2: float) -> float:
    """The bearing halfway between two, the short way round."""
    return b1 + ((b2 - b1 + 180) % 360 - 180) / 2


def road_neighbours(
    ends: pd.DataFrame, starts: set[int], neighbours: set[int]
) -> pd.DataFrame:
    """``neighbours`` within ``NEIGHBOUR_MAX_KM`` by road of each of ``starts``,
    any street (issue #33's area trend): one row per
    (``centreline_intersection_id``, ``neighbour_id``), never the start itself."""
    import networkx as nx

    graph = nx.Graph()
    graph.add_weighted_edges_from(  # shortest parallel segment added last, wins
        (
            (r.a, r.b, r.length_m)
            for r in ends.sort_values("length_m", ascending=False).itertuples()
            if r.a != r.b
        ),
        weight="length",
    )
    out = [
        (start, node)
        for start in sorted(starts & set(graph))
        for node in nx.single_source_dijkstra_path_length(
            graph, start, cutoff=NEIGHBOUR_MAX_KM * 1000, weight="length"
        )
        if node in neighbours and node != start
    ]
    return pd.DataFrame(out, columns=["centreline_intersection_id", "neighbour_id"])
