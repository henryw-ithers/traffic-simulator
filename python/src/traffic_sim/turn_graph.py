"""The turn graph and its movement features (issue #32, group 4 of #25).

The graph's nodes are **directed segments**: each surface road segment
(``network_features.NETWORK_CODES``) in each direction today's Centreline
lets traffic drive it. Its edges are the turns from a segment arriving at an
intersection onto another leaving it, less U-turns and less all-day turn
restrictions (``turn_restrictions``) known by then.

Per counted intersection, TMC approach and movement (the approach and exit
legs as for one-way legs: the leg nearest each side's compass axis):

- ``onward_route_km``: the length of the road the movement continues onto, in
  its direction of travel. From the exit segment, the route carries on along
  strokes' pairing (``network_features.pair_ends``: straightest on, jogs and
  the continuations file) where the turn is allowed; where it isn't, or the
  end is unpaired, onto the straightest allowed turn within ``MERGE_DEG``
  (westbound Dupont St into Dundas St W), until no such turn is left. Null
  when the exit leg can't be driven away from the intersection.
- ``movement_betweenness`` and ``movement_betweenness_time``: the share of
  shortest routes between directed segments that make this turn, by distance
  and by travel time, from ``TURN_GRAPH_SOURCES`` seeded source segments. 0
  for a turn the graph doesn't have (banned, or into or out of a one-way the
  wrong way). Travel time is length over speed: OpenStreetMap ``maxspeed`` of
  the segment's matched way, else the default for its road class
  (``reference/speed_defaults_by_road_class.csv``).

Point in time: restrictions known on different dates make different graphs.
Each restriction's ``known_from`` is rounded up to a January 1 (layout
changes date some mid-year), and a count dated D uses the graph of every
restriction known from a date before D; ``turn_graph_known_from`` is that
graph's latest date, null for the graph with none. One-ways and speeds are
today's, like part 1's through routes.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from heapq import heappop, heappush
from random import Random

import duckdb
import pandas as pd

from traffic_sim.network_features import MERGE_DEG, _deflection, _leg_per_side, side
from traffic_sim.pipeline import REFERENCE_DIR
from traffic_sim.staging import sql_string

SPEED_DEFAULTS_FILE = REFERENCE_DIR / "speed_defaults_by_road_class.csv"
TURN_GRAPH_SOURCES = 500  # of about 83,000 directed segments; 14 graphs, 2 weights
TURN_GRAPH_SEED = 20261209
MOVEMENTS = {1: "left", 2: "through", 3: "right"}  # sides clockwise from the approach
MPH = re.compile(r"^(\d+)\s*mph$")


def segment_speeds(con: duckdb.DuckDBPyConnection, t: dict[str, str]) -> pd.DataFrame:
    """``segment``, ``speed_kmh`` and ``speed_source`` (``osm`` or ``default``)
    for every Centreline segment with a default for its road class."""
    found = con.sql(f"""
        SELECT s.centreline_segment_id AS segment, d.speed_kmh,
            w.tags['maxspeed'] AS maxspeed
        FROM {t["segments"]} AS s
        JOIN read_csv({sql_string(SPEED_DEFAULTS_FILE)}, header = true) AS d
            USING (road_class)
        LEFT JOIN {t["segment_ways"]} AS m USING (centreline_segment_id)
        LEFT JOIN {t["ways"]} AS w USING (osm_way_id)
        """).df()

    def kmh(text) -> float | None:
        if not isinstance(text, str):
            return None
        if text.strip().isdigit():
            return float(text) or None
        mph = MPH.match(text.strip())
        return float(mph[1]) * 1.609344 if mph else None

    osm = found.maxspeed.map(kmh)
    return pd.DataFrame({
        "segment": found.segment,
        "speed_kmh": osm.fillna(found.speed_kmh.astype(float)),
        "speed_source": osm.notna().map({True: "osm", False: "default"}),
    })  # fmt: skip


def _known(day: date) -> date:
    """Rounded up to a January 1."""
    return day if (day.month, day.day) == (1, 1) else date(day.year + 1, 1, 1)


class TurnGraph:
    """Today's directed segments and turns, before any restriction."""

    def __init__(self, ends: pd.DataFrame, partner: dict, speeds: dict[int, float]):
        self.nodes: list[tuple[int, int, int]] = []  # (segment, from, to)
        self.index: dict[tuple[int, int], int] = {}  # (segment, from) -> node
        self.km: list[float] = []
        self.hours: list[float] = []
        self.bearing: dict[tuple[int, int], float] = {}  # (segment, at) leaving
        for r in ends.itertuples(index=False):
            if r.a == r.b:
                continue
            self.bearing[(r.segment, r.a)] = r.a_bearing
            self.bearing[(r.segment, r.b)] = r.b_bearing
            code = 0 if pd.isna(r.oneway_dir_code) else r.oneway_dir_code
            for start, end, allowed in ((r.a, r.b, code != -1), (r.b, r.a, code != 1)):
                if allowed:
                    self.index[(r.segment, start)] = len(self.nodes)
                    self.nodes.append((r.segment, start, end))
                    self.km.append(r.length_m / 1000)
                    self.hours.append(r.length_m / 1000 / speeds[r.segment])
        leaving = defaultdict(list)
        for i, (_, start, _) in enumerate(self.nodes):
            leaving[start].append(i)
        # (node in, node out, intersection, approach side, movement)
        self.turns: list[tuple[int, int, int, str, str]] = []
        for i, (segment, _, end) in enumerate(self.nodes):
            approach = side(self.bearing[(segment, end)])
            for j in leaving[end]:
                if self.nodes[j][0] != segment:
                    exit_side = side(self.bearing[(self.nodes[j][0], end)])
                    steps = ("NESW".index(exit_side) - "NESW".index(approach)) % 4
                    self.turns.append((i, j, end, approach, MOVEMENTS.get(steps)))
        self.partner = partner

    def allowed(self, banned: set[tuple[int, str, str]]) -> list[int]:
        """The turns (indices into ``turns``) no restriction in ``banned``
        (intersection, approach, movement) bans."""
        return [
            k
            for k, (_, _, node, approach, movement) in enumerate(self.turns)
            if (node, approach, movement) not in banned
        ]

    def successors(self, allowed: list[int]) -> dict[int, int]:
        """Each node's next node along its road, where the road goes on."""
        out = defaultdict(list)
        for k in allowed:
            i, j, *_ = self.turns[k]
            out[i].append(j)
        successor: dict[int, int] = {}
        for i, (segment, _, end) in enumerate(self.nodes):
            paired = self.partner.get((segment, end))
            j = self.index.get(paired) if paired else None
            if j is not None and (paired[1] != end or j in out[i]):
                successor[i] = j  # a jog's far side, or an allowed turn
                continue
            here = self.bearing[(segment, end)]
            options = [
                (_deflection(here, self.bearing[(self.nodes[j][0], end)]), j)
                for j in out[i]
            ]
            if options and (best := min(options))[0] <= MERGE_DEG:
                successor[i] = best[1]
        return successor

    def onward_km(self, allowed: list[int]) -> list[float]:
        """Each node's ``onward_route_km``."""
        successor = self.successors(allowed)
        km: dict[int, float] = {}
        for start in range(len(self.nodes)):
            path, on_path = [], set()
            i = start
            while i is not None and i not in km and i not in on_path:
                path.append(i)
                on_path.add(i)
                i = successor.get(i)
            if i is not None and i in on_path:  # a loop: each node on it goes round
                loop = path[path.index(i) :]
                total = sum(self.km[n] for n in loop)
                for n in loop:
                    km[n] = total
                path = path[: path.index(i)]
            tail = km.get(i, 0.0) if i is not None else 0.0
            for n in reversed(path):
                tail = km[n] = self.km[n] + tail
        return [km[i] for i in range(len(self.nodes))]

    def betweenness(self, allowed: list[int], weight: list[float]) -> dict[int, float]:
        """Each allowed turn's share of shortest routes from the seeded sources
        (Brandes' algorithm; with real-valued weights, ties are ignored)."""
        n = len(self.nodes)
        out: list[list[tuple[int, int]]] = [[] for _ in range(n)]
        for k in allowed:
            i, j, *_ = self.turns[k]
            out[i].append((j, k))
        sources = Random(TURN_GRAPH_SEED).sample(range(n), min(TURN_GRAPH_SOURCES, n))
        score: dict[int, float] = defaultdict(float)
        for s in sources:
            dist = [float("inf")] * n
            via = [-1] * n  # the turn each node is reached by
            dist[s] = 0.0
            order, heap = [], [(0.0, s)]
            while heap:
                d, i = heappop(heap)
                if d > dist[i]:
                    continue
                order.append(i)
                for j, k in out[i]:
                    if d + weight[j] < dist[j]:
                        dist[j] = d + weight[j]
                        via[j] = k
                        heappush(heap, (dist[j], j))
            below = [0.0] * n
            for j in reversed(order[1:]):
                k = via[j]
                routes = 1.0 + below[j]
                below[self.turns[k][0]] += routes
                score[k] += routes
        scale = len(sources) * max(n - 1, 1)
        return {k: v / scale for k, v in score.items()}


def turn_graph_features(
    graph: TurnGraph,
    ends: pd.DataFrame,
    restrictions: pd.DataFrame,
    intersections: set[int],
    last: date,
) -> pd.DataFrame:
    """One row per intersection in ``intersections``, approach, movement and
    graph: the features, ``turn_graph_known_from``, and the count dates the
    graph serves, ``after`` (exclusive) to ``until`` (inclusive).

    ``restrictions`` has ``centreline_intersection_id``, ``approach``,
    ``movement`` and ``known_from`` of each all-day ban. No graph is built
    for restrictions known only from ``last`` (the latest count date) on.
    """
    legs = defaultdict(list)  # intersection -> [(bearing, segment)]
    far = {}  # (segment, one end) -> the other end
    for r in ends.itertuples(index=False):
        if r.a != r.b:
            legs[r.a].append((r.a_bearing, r.segment))
            legs[r.b].append((r.b_bearing, r.segment))
            far[(r.segment, r.a)], far[(r.segment, r.b)] = r.b, r.a
    movements = []  # (intersection, approach, movement, node in, node out)
    for node in sorted(intersections & legs.keys()):
        here = legs[node]
        sides = _leg_per_side([bearing for bearing, _ in here])
        per_side = {leg_side: here[i][1] for leg_side, i in sides.items()}
        for approach, segment in per_side.items():
            for steps, movement in MOVEMENTS.items():
                exit_side = "NESW"[("NESW".index(approach) + steps) % 4]
                exit_segment = per_side.get(exit_side)
                if exit_segment is None:
                    continue
                inbound = graph.index.get((segment, far[(segment, node)]))
                outbound = graph.index.get((exit_segment, node))
                movements.append((node, approach, movement, inbound, outbound))
    turn_of = {(i, j): k for k, (i, j, *_) in enumerate(graph.turns)}
    dated = defaultdict(set)
    for r in restrictions.itertuples(index=False):
        known = _known(pd.Timestamp(r.known_from).date())
        dated[known].add((r.centreline_intersection_id, r.approach, r.movement))
    cutoffs = sorted(c for c in dated if c < last)
    rows = []
    banned: set[tuple[int, str, str]] = set()
    for v, known in enumerate([None, *cutoffs]):
        if known is not None:
            banned |= dated[known]
        allowed = graph.allowed(banned)
        onward = graph.onward_km(allowed)
        by_km = graph.betweenness(allowed, graph.km)
        by_time = graph.betweenness(allowed, graph.hours)
        after = known or date.min
        until = cutoffs[v] if v < len(cutoffs) else date.max
        for node, approach, movement, i, j in movements:
            k = turn_of.get((i, j)) if i is not None and j is not None else None
            rows.append((
                node, approach, movement,
                onward[j] if j is not None else None,
                by_km.get(k, 0.0), by_time.get(k, 0.0), known, after, until,
            ))  # fmt: skip
    return pd.DataFrame(
        rows,
        columns=["centreline_intersection_id", "approach", "movement",
                 "onward_route_km", "movement_betweenness",
                 "movement_betweenness_time", "turn_graph_known_from", "after",
                 "until"],
    )  # fmt: skip
