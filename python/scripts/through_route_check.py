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

Run from ``python/`` after ``traffic-sim build``:
``uv run python scripts/through_route_check.py``.
"""

from pathlib import Path

import pandas as pd

from traffic_sim.examples import CONTINUATIONS_FILE, TABLES
from traffic_sim.marts import projected
from traffic_sim.network_features import (
    NETWORK_CODES,
    load_continuations,
    segment_ends,
    strokes,
    through_routes,
)
from traffic_sim.pipeline import connect

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
RADIUS_M = 1500.0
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
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
