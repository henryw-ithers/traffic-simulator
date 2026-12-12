"""Issue #20's sanity check: where Henry's through-route corridors rank on the
through-route features against other Study Area streets of the same road class.

For each corridor, its junction is the closest pair of intersections on its
first two streets, and its segments are those of its streets within
``RADIUS_M`` of the junction. ``joined`` says whether one stroke carries all
its streets, counting a stroke merged into another (see ``network_features``).
``expect`` is Henry's call: ``high`` for a through route, ``low`` for a street
whose traffic disperses rather than carrying on. ``stroke_pct`` is the
percentile of the median stroke length of the corridor's first street (the
one whose continuation is in question), and
``betweenness_pct`` of its segments' median betweenness (the mean of each
segment's two ends), among Study Area segments of the corridor's most
common road class.

Issue #32 adds the turn graph (``turn_graph``, today's restrictions): the
corridor's movement is the turn from its first street onto its second at the
junction that leads on to its third street if it has one, else the
straightest. ``onward_km`` is that movement's ``onward_route_km``, and
``onward_pct``, ``movement_pct`` and ``movement_time_pct`` the percentiles of
it and of its movement betweenness by distance and by travel time among
Study Area turns from roads of the same class.

Run from ``python/`` after ``traffic-sim build``:
``uv run python scripts/through_route_check.py``.
"""

from collections import defaultdict
from pathlib import Path

import pandas as pd

from traffic_sim import pipeline
from traffic_sim.examples import CONTINUATIONS_FILE, TABLES
from traffic_sim.layout_history import load_layout_history
from traffic_sim.marts import projected
from traffic_sim.network_features import (
    NETWORK_CODES,
    _deflection,
    load_continuations,
    pair_ends,
    segment_ends,
    strokes,
    through_routes,
)
from traffic_sim.pipeline import connect
from traffic_sim.turn_graph import TurnGraph, segment_speeds
from traffic_sim.turn_restrictions import restriction_tables

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
RADIUS_M = 1500.0
BETWEEN_KM = 0.2
HIGH = [
    ["Dovercourt Rd", "Oakwood Ave"],
    ["Jameson Ave", "Lansdowne Ave"],
    ["Howard Park Ave", "Dundas St W"],
    ["Dupont St", "Dundas St W"],
    ["Avenue Rd", "Queen's Park", "University Ave"],
    ["Spadina Ave", "Spadina Rd"],
    ["Carlton St", "College St"],
    ["Queen St W", "The Queensway"],
    ["King St W", "Roncesvalles Ave"],
    ["Dundas St W", "Roncesvalles Ave"],
    ["Bloor St E", "Prince Edward Viaduct", "Danforth Ave"],
    # Henry, 2026-12-08 (#28): northbound only, onto Bloor and over the viaduct
    ["Parliament St", "Bloor St E", "Prince Edward Viaduct", "Danforth Ave"],
    ["Laird Dr", "Leaside Bdge", "Millwood Rd"],
    ["Front St E", "Wellington St E"],
    ["Chaplin Cres", "Davisville Ave"],
    ["Jarvis St", "Mount Pleasant Rd"],
]
LOW = [
    ["Annette St", "Dundas St W"],  # the local leg at Dupont
    ["Parkside Dr", "Keele St"],  # disperses to Howard Park, Bloor and Garden
    # The Kingsway's south end: disperses between the Gardiner and the Queensway
    ["South Kingsway", "The Queensway"],
]
CORRIDORS = [(names, "high") for names in HIGH] + [(names, "low") for names in LOW]


def main() -> None:
    con = connect()
    segments = f"read_parquet('{DATA_DIR / TABLES['segments']}')"
    ends = segment_ends(con, segments)
    known = load_continuations(CONTINUATIONS_FILE)
    stroke, length, merges = strokes(ends, known)
    nodes = through_routes(ends, known).set_index("centreline_intersection_id")
    where = con.sql(f"""
        SELECT s.centreline_segment_id AS segment, s.road_class,
            i.in_study_area, ST_X({projected("i.location")}) AS x,
            ST_Y({projected("i.location")}) AS y
        FROM {segments} AS s
        JOIN read_parquet('{DATA_DIR / TABLES["intersections"]}') AS i
            ON i.centreline_intersection_id = s.from_intersection_id
        WHERE {NETWORK_CODES}
        """).df()
    seg = ends.merge(where, on="segment")
    seg["stroke"] = seg.segment.map(stroke)
    seg["stroke_km"] = seg.stroke.map(length)
    seg["betweenness"] = (
        seg.a.map(nodes.betweenness).fillna(0) + seg.b.map(nodes.betweenness).fillna(0)
    ) / 2
    study = seg[seg.in_study_area]

    t = {name: f"read_parquet('{DATA_DIR / path}')" for name, path in TABLES.items()}
    speeds = segment_speeds(con, t)
    kmh = dict(zip(speeds.segment, speeds.speed_kmh, strict=True))
    graph = TurnGraph(ends, pair_ends(ends, known)[0], kmh)
    restriction_tables(
        con, DATA_DIR / "staged", load_layout_history(pipeline.LAYOUT_HISTORY_FILE)
    )
    banned = set(con.execute("""SELECT centreline_intersection_id, approach, movement
        FROM restricted_movements WHERE rule IS NULL""").fetchall())
    allowed = graph.allowed(banned)
    open_turns = set(allowed)
    onward = graph.onward_km(allowed)
    successor = graph.successors(allowed)
    by_km = graph.betweenness(allowed, graph.km)
    by_time = graph.betweenness(allowed, graph.hours)
    in_study = dict(con.execute(f"""SELECT centreline_intersection_id, in_study_area
            FROM {t["intersections"]}""").fetchall())
    road_class = dict(zip(seg.segment, seg.road_class, strict=True))
    name = dict(zip(ends.segment, ends.street_name, strict=True))
    turns = pd.DataFrame(
        [
            (k, i, j, node, road_class.get(graph.nodes[i][0]), onward[j],
             by_km.get(k, 0.0), by_time.get(k, 0.0))
            for k, (i, j, node, _, movement) in enumerate(graph.turns)
            if movement and k in open_turns and in_study.get(node)
        ],
        columns=["turn", "i", "j", "node", "road_class", "onward_km", "km", "time"],
    )  # fmt: skip

    def reaches(j: int, street: str) -> bool:
        seen = set()
        while j is not None and j not in seen:
            if name[graph.nodes[j][0]] == street:
                return True
            seen.add(j)
            j = successor.get(j)
        return False

    turns_from = defaultdict(list)
    for k, (i, j, *_) in enumerate(graph.turns):
        if k in open_turns:
            turns_from[i].append((k, j))

    def movement(names: list[str]) -> tuple[int, int] | None:
        """The corridor's turn from its first street towards its second and the
        directed segment of the second it carries on along: a direct turn, or
        the road's own continuation across a jog or a piece of under
        ``BETWEEN_KM`` between them (Dovercourt Rd jogs into Oakwood Ave)."""
        options = []
        for i, (segment, *_) in enumerate(graph.nodes):
            if name[segment] != names[0]:
                continue
            for k, j in turns_from[i]:
                if name[graph.nodes[j][0]] == names[1]:
                    options.append((k, j))
            j, between = successor.get(i), 0.0
            while j is not None and name[graph.nodes[j][0]] != names[1]:
                between += graph.km[j]
                j = successor.get(j) if between < BETWEEN_KM else None
            if j is not None:
                first = next(
                    (k for k, x in turns_from[i]
                     if x == successor[i] or graph.nodes[x][2] == graph.nodes[j][1]),
                    None,
                )  # fmt: skip
                if first is not None:
                    options.append((first, j))
        if not options:
            return None

        def rank(option: tuple[int, int]) -> tuple[bool, float]:
            k, j = option
            i, x, node, *_ = graph.turns[k]
            onto = (graph.nodes[x][0], node)
            return (
                not (len(names) > 2 and reaches(j, names[2])),
                _deflection(
                    graph.bearing[(graph.nodes[i][0], node)], graph.bearing[onto]
                ),
            )

        return min(options, key=rank)

    rows = []
    for names, expect in CORRIDORS:
        on = [seg[seg.street_name == n] for n in names]
        pairs = on[0][["x", "y"]].merge(on[1][["x", "y"]], how="cross")
        nearest = ((pairs.x_x - pairs.x_y) ** 2 + (pairs.y_x - pairs.y_y) ** 2).idxmin()
        jx, jy = pairs.loc[nearest, ["x_x", "y_x"]]
        near = pd.concat(on[:1] + on[1:])
        near = near[(near.x - jx) ** 2 + (near.y - jy) ** 2 <= RADIUS_M**2]
        reach = [
            set(o.stroke).union(*(merges.get(s, set()) for s in o.stroke)) for o in on
        ]
        joined = bool(set.intersection(*reach))
        road_class = near.road_class.mode()[0]
        same = study[study.road_class == road_class]
        first = near[near.street_name == names[0]]
        km, betweenness = first.stroke_km.median(), near.betweenness.median()
        rows.append(
            {
                "corridor": " / ".join(names),
                "expect": expect,
                "road_class": road_class,
                "joined": "yes" if joined else "no",
                "stroke_km": round(km, 1),
                "stroke_pct": round((same.stroke_km < km).mean() * 100),
                "betweenness_pct": round((same.betweenness < betweenness).mean() * 100),
            }
        )
        turn = movement(names)
        alike = turns[turns.road_class == road_class]
        if turn is not None:
            k, j = turn
            km, time = by_km.get(k, 0.0), by_time.get(k, 0.0)
            rows[-1] |= {
                "onward_km": round(onward[j], 1),
                "onward_pct": round((alike.onward_km < onward[j]).mean() * 100),
                "movement_pct": round((alike.km < km).mean() * 100),
                "movement_time_pct": round((alike.time < time).mean() * 100),
            }
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
