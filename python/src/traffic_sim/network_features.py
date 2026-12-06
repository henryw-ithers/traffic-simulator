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
from heapq import heappop, heappush

import duckdb
import pandas as pd

from traffic_sim.marts import projected

NETWORK_CODES = (
    "road_class_code BETWEEN 201200 AND 201899 AND road_class_code % 100 = 0"
    " AND road_class_code <> 201700"
)
"""Surface roads: arterials to locals, less laneways, and no expressways or
ramps (a ramp would join a street's stroke to an expressway's)."""

LOOK_AHEAD_M = 20.0  # a segment's direction at an end: towards the point this far in
JOG_M = 80.0
MAX_DEFLECTION_DEG = 45.0
MERGE_DEG = 60.0
BETWEENNESS_SOURCES = 1000  # of about 32,600; about 0.15 s each
BETWEENNESS_SEED = 20261205
NEIGHBOUR_MAX_KM = 2.0
SIDES = "NESW"


def segment_ends(con: duckdb.DuckDBPyConnection, segments: str) -> pd.DataFrame:
    """One row per network segment: its ends ``a`` and ``b``, name, length in
    metres and the bearing (degrees clockwise from north) leaving each end."""
    return con.sql(f"""
        WITH s AS (
            SELECT centreline_segment_id AS segment, street_name,
                from_intersection_id AS a, to_intersection_id AS b,
                ST_LineMerge({projected("geometry")}) AS g
            FROM {segments}
            WHERE {NETWORK_CODES} AND from_intersection_id IS NOT NULL
                AND to_intersection_id IS NOT NULL
        ), m AS (SELECT *, ST_Length(g) AS length_m FROM s WHERE ST_Length(g) > 0)
        SELECT segment, street_name, a, b, length_m,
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


def strokes(
    ends: pd.DataFrame,
) -> tuple[dict[int, int], pd.Series, dict[int, set[int]]]:
    """Join segments into strokes: each segment's stroke ID, each stroke's
    length in km (merges included), and the strokes each stroke merges into."""
    rows = list(ends.itertuples(index=False))
    leaving = defaultdict(list)  # intersection -> [(segment, bearing)]
    for r in rows:
        if r.a != r.b:  # a loop continues nothing
            leaving[r.a].append((r.segment, r.a_bearing))
            leaving[r.b].append((r.segment, r.b_bearing))
    joined = _UnionFind()
    used: set[tuple[int, int]] = set()  # (segment, intersection) ends joined

    def join_best(candidates: list[tuple[float, int, int, int, int]]) -> None:
        for _, s1, n1, s2, n2 in sorted(candidates):
            if (s1, n1) not in used and (s2, n2) not in used:
                used.update({(s1, n1), (s2, n2)})
                joined.union(s1, s2)

    for node, ends_here in leaving.items():
        limit = 180.0 if len(ends_here) == 2 else MAX_DEFLECTION_DEG
        join_best([
            (d, s1, node, s2, node)
            for i, (s1, b1) in enumerate(ends_here)
            for s2, b2 in ends_here[i + 1 :]
            if s1 != s2 and (d := _deflection(b1, b2)) <= limit
        ])  # fmt: skip
    # A jog: two ends left over either side of a short connecting segment
    # continue each other as if they met at one point.
    join_best([
        (d, s1, r.a, s2, r.b)
        for r in rows if r.length_m < JOG_M and r.a != r.b
        for s1, b1 in leaving[r.a] if s1 != r.segment and (s1, r.a) not in used
        for s2, b2 in leaving[r.b] if s2 not in (r.segment, s1)
        and (s2, r.b) not in used and (d := _deflection(b1, b2)) <= MAX_DEFLECTION_DEG
    ])  # fmt: skip
    stroke = {r.segment: joined.find(r.segment) for r in rows}
    merges: dict[int, set[int]] = defaultdict(set)
    for node, ends_here in leaving.items():
        for s1, b1 in ends_here:
            if len(ends_here) < 3 or (s1, node) in used:
                continue
            d, s2 = min((_deflection(b1, b2), s2) for s2, b2 in ends_here if s2 != s1)
            if d <= MERGE_DEG and stroke[s2] != stroke[s1]:
                merges[stroke[s1]].add(stroke[s2])
    own = ends.groupby(ends.segment.map(stroke)).length_m.sum() / 1000
    length = own + pd.Series(
        {s: sum(own[t] for t in into) for s, into in merges.items()}, dtype=float
    ).reindex(own.index, fill_value=0.0)
    return stroke, length, dict(merges)


def through_routes(ends: pd.DataFrame) -> pd.DataFrame:
    """``centreline_intersection_id``, ``through_route_km``,
    ``crossing_route_km`` and ``betweenness`` for every network intersection."""
    import networkx as nx  # the data extra; only examples needs it

    stroke, length, _ = strokes(ends)
    at = defaultdict(set)
    for r in ends.itertuples(index=False):
        at[r.a].add(stroke[r.segment])
        at[r.b].add(stroke[r.segment])
    graph = nx.Graph()
    for r in ends.sort_values("length_m", ascending=False).itertuples(index=False):
        if r.a != r.b:  # shortest parallel segment wins
            graph.add_edge(r.a, r.b, length=r.length_m)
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


def side(bearing: float) -> str:
    """The compass side, N, E, S or W, a road leaving at ``bearing`` is on."""
    return SIDES[round(bearing / 90) % 4]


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
        best: dict[str, tuple[float, int]] = {}
        for i, (_, _, _, bearing, _) in enumerate(legs[start]):
            off_axis = abs((bearing + 45) % 90 - 45)
            if side(bearing) not in best or off_axis < best[side(bearing)][0]:
                best[side(bearing)] = (off_axis, i)
        for leg_side, (_, i) in best.items():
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
