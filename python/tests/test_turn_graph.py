"""Examples seam tests for the turn graph (issue #32, group 4 of #25).

Three separate pieces of fixture network, Centreline roads only unless said:

- **The Dupont junction** J (500). Dupont St comes in from the east (leaving
  J at a bearing of 100 degrees, 300 m) and ends at J; Dundas St W runs
  straight through, north-north-west (335 degrees, two 1 km segments) and
  south-south-east (155 degrees, 300 m). Dupont's end is 55 degrees off
  Dundas north, so westbound Dupont merges into it.
- **The crossing** C (100), four 400 to 550 m Major Arterial legs, with an
  OpenStreetMap restriction banning the northbound left turn (S approach onto
  the W leg), first in the 2022 snapshot. The east leg is one-way westbound,
  towards C. Counts on 2020-05-05 and 2022-05-03.
- **Two routes** from P (600) to Q (601): straight east along Local Rd (500
  m), or north up Fast Ave to R (602) and back down to Q (739 m, a Major
  Arterial). Local Rd carries on east of Q through T (603) for 900 m; Local
  Rd also comes in from the south, from S0 (604). By distance the short way
  wins, by travel time (the reference file's default speeds: Local slower than Major
  Arterial) the long way does.
- **The same two routes again** from P2 (700), but OpenStreetMap ways along
  Fast Ave tag it ``maxspeed=20 mph``, slower than Local Rd's default.
"""

import json
import math

import duckdb
import pytest
import yaml

from centreline_fixtures import intersection_row, segment_row, write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract, write_snapshot
from test_build_signals import STUDY_AREA, signal_row, write_signals
from test_examples import count
from test_examples_turn_restrictions import crossing, hour, restriction
from timing_fixtures import write_timing_fixture
from tmc_fixtures import write_tmc
from traffic_sim.examples import examples
from traffic_sim.pipeline import build

LAT = 43.65
M_LON = 1 / (111_320 * math.cos(math.radians(LAT)))  # degrees of longitude a metre
M_LAT = 1 / 111_132


def towards(lon: float, lat: float, bearing: float, metres: float) -> tuple:
    b = math.radians(bearing)
    return (lon + metres * math.sin(b) * M_LON, lat + metres * math.cos(b) * M_LAT)


J = (-79.39, LAT)
C = (-79.37, LAT)
P = (-79.385, 43.62)
P2 = (-79.375, 43.62)
TWO_ROUTES = {  # the last two digits of each node, and its place from P
    "00": (0, 0),
    "01": (90, 500),  # Q
    "02": (0, 200),  # R
    "03": (90, 800),  # T
    "04": (180, 300),  # S0
    "05": (90, 1100),
    "06": (90, 1400),
}
NODES = {
    "500": J,
    "501": towards(*J, 100, 300),  # Dupont's east end
    "502": towards(*J, 335, 1000),
    "503": towards(*J, 335, 2000),  # Dundas north end
    "504": towards(*J, 155, 300),  # Dundas south end
    "100": C,
    "101": (C[0], LAT + 0.005),
    "102": (C[0], LAT - 0.005),
    "103": (C[0] + 0.005, LAT),
    "104": (C[0] - 0.005, LAT),
    **{
        f"{h}{k}": towards(*start, bearing, metres)
        for h, start in (("6", P), ("7", P2))
        for k, (bearing, metres) in TWO_ROUTES.items()
    },
}


def road(sid: str, name: str, a: str, b: str, code: str, desc: str, oneway=""):
    return segment_row(sid, name, a, b, oneway, "", code, desc,
                       [list(NODES[a]), list(NODES[b])])  # fmt: skip


def two_routes(h: str) -> list[dict]:
    return [
        road(f"{h}1", "Local Rd", f"{h}00", f"{h}01", "201500", "Local"),
        road(f"{h}2", "Fast Ave", f"{h}00", f"{h}02", "201200", "Major Arterial"),
        road(f"{h}3", "Fast Ave", f"{h}02", f"{h}01", "201200", "Major Arterial"),
        road(f"{h}4", "Local Rd", f"{h}01", f"{h}03", "201500", "Local"),
        road(f"{h}5", "Local Rd", f"{h}04", f"{h}00", "201500", "Local"),
        road(f"{h}6", "Local Rd", f"{h}03", f"{h}05", "201500", "Local"),
        road(f"{h}7", "Local Rd", f"{h}05", f"{h}06", "201500", "Local"),
    ]


SEGMENTS = [
    road("51", "Dupont St", "501", "500", "201300", "Minor Arterial"),
    road("52", "Dundas St W", "500", "502", "201300", "Minor Arterial"),
    road("53", "Dundas St W", "502", "503", "201300", "Minor Arterial"),
    road("54", "Dundas St W", "504", "500", "201300", "Minor Arterial"),
    road("11", "North Rd", "100", "101", "201200", "Major Arterial"),
    road("12", "South Rd", "102", "100", "201200", "Major Arterial"),
    # One-way against its digitized direction: westbound, from 103 to C.
    road("13", "East Rd", "100", "103", "201200", "Major Arterial", "-1"),
    road("14", "West Rd", "100", "104", "201200", "Major Arterial"),
    *two_routes("6"),
    *two_routes("7"),
]
INTERSECTIONS = [
    intersection_row(cid, f"{cid}1", f"Node {cid}", "MJRSL", "", "1", "", lon, lat)
    for cid, (lon, lat) in NODES.items()
]
NODES_C, WAYS_C = crossing(1, C[0], 10)  # ways 10 N, 11 S, 12 E, 13 W
NO_LEFT = restriction(20, 11, 1, 13, restriction="no_left_turn")
# Fast Ave from P2: OSM nodes 7000 (P2), 7002 (R) and 7001 (Q).
NODES_FAST = [(7000 + k, *NODES[f"70{k}"]) for k in range(3)]
WAYS_FAST = [
    (70, [7000, 7002], {"highway": "primary", "maxspeed": "20 mph"}),
    (71, [7002, 7001], {"highway": "primary", "maxspeed": "20 mph"}),
]
COUNTS = [
    count("1", "2020-05-05", "500", J[0]),
    count("2", "2020-05-05", "100", C[0]),
    count("3", "2022-05-03", "100", C[0]),
    count("4", "2020-05-05", "600", P[0]),
    count("5", "2020-05-05", "700", P2[0]),
]
COUNTS[3]["latitude"] = COUNTS[4]["latitude"] = str(P[1])

COLUMNS = (
    "onward_route_km, movement_betweenness, movement_betweenness_time, "
    "turn_graph_known_from"
)


@pytest.fixture(scope="module")
def rows(tmp_path_factory: pytest.TempPathFactory) -> dict:
    tmp_path = tmp_path_factory.mktemp("turn_graph")
    study_area = tmp_path / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    write_signals(raw_dir, [signal_row("0002", *C, "TransSuite", "SA1")])
    write_centreline(raw_dir, segments=SEGMENTS, intersections=INTERSECTIONS)
    write_tmc(raw_dir, "tmc_raw_data_2020_2029.csv", "2026-11-21",
              [row for c in COUNTS for row in hour(c, 8)])  # fmt: skip
    write_timing_fixture(raw_dir)
    write_extract(raw_dir, NODES_C + NODES_FAST, WAYS_C + WAYS_FAST, [NO_LEFT])
    write_snapshot(raw_dir, 2015, NODES_C, WAYS_C)
    write_snapshot(raw_dir, 2022, NODES_C, WAYS_C, [NO_LEFT])
    write_gtfs(raw_dir)
    history = tmp_path / "layout_history.yaml"
    history.write_text(yaml.safe_dump([]))
    build(raw_dir, data_dir, study_area=study_area, layout_history=history)
    examples(data_dir, tmp_path / "examples", layout_history=history)
    result = duckdb.connect().execute(f"""
        SELECT count_id, approach, movement, {COLUMNS}
        FROM '{tmp_path / "examples" / "examples.parquet"}'
        """)
    return {row[:3]: row[3:] for row in result.fetchall()}


def test_westbound_dupont_carries_on_along_dundas_but_not_the_other_way(
    rows: dict,
) -> None:
    # Westbound Dupont (E approach) bears right onto Dundas north: 2 km on.
    assert rows[(1, "E", "right")][0] == pytest.approx(2.0, abs=0.02)
    # Southbound Dundas (N approach) turning onto Dupont: only Dupont's 300 m,
    # though part 1's stroke merges Dupont into Dundas both ways.
    assert rows[(1, "N", "left")][0] == pytest.approx(0.3, abs=0.01)
    # Straight on, it continues along Dundas's 300 m south.
    assert rows[(1, "N", "through")][0] == pytest.approx(0.3, abs=0.01)


def test_a_restriction_leaves_the_graph_only_once_known(rows: dict) -> None:
    # The northbound left at C is first in the 2022 snapshot: the 2020 count's
    # graph still has it, the 2022 count's doesn't.
    _, betweenness_2020, time_2020, known_2020 = rows[(2, "S", "left")]
    _, betweenness_2022, time_2022, known_2022 = rows[(3, "S", "left")]
    assert betweenness_2020 > 0 and time_2020 > 0 and known_2020 is None
    assert (betweenness_2022, time_2022) == (0, 0)
    assert str(known_2022) == "2022-01-01"


def test_a_one_way_street_is_driven_only_its_way(rows: dict) -> None:
    # East Rd runs westbound only, towards C: nothing turns into it ...
    assert rows[(2, "S", "right")][:2] == (None, 0)
    # ... but it feeds C: westbound straight on reaches West Rd's 400 m.
    onward, betweenness, *_ = rows[(2, "E", "through")]
    assert onward == pytest.approx(0.4, abs=0.01) and betweenness > 0


def test_travel_time_favours_the_faster_longer_road(rows: dict) -> None:
    # Northbound at P: right along Local Rd is the shortest way to Q and T,
    # straight up Fast Ave the quickest.
    _, right_km, right_time, _ = rows[(4, "S", "right")]
    _, through_km, through_time, _ = rows[(4, "S", "through")]
    assert right_km > through_km
    assert through_time > right_time


def test_an_openstreetmap_maxspeed_overrides_the_default(rows: dict) -> None:
    # At 20 mph Fast Ave is slower than Local Rd's default: right wins by time.
    _, _, right_time, _ = rows[(5, "S", "right")]
    _, _, through_time, _ = rows[(5, "S", "through")]
    assert right_time > through_time
