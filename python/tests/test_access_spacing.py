"""Part 2a group 6 (issue #34) at the examples seam: expressway access and
signal spacing. Build a fixture, run ``examples``, read its output.

The fixture network (north is up; about 222 m between rows)::

    D --ramp-- R                 L2 --expressway-- Z
    |          |                 |
    C          | expressway      L1        K2
    |          |                           |
    B          |                           K1
    |          |
    A          Q

Main St runs A-B-C-D. The ramp leaves Main St at D and joins an expressway
that runs south to Q, about 80 m east of A but not connected to it: A's road
distance to a ramp is up Main St to D. Local St (L1-L2) meets an expressway at
L2 directly, as Allen Rd meets Eglinton Ave. Island St (K1-K2) reaches neither.

Signals on Main St: at D since 1990, and at B since 2021-01-01. A and C are
counted in 2019 and 2022.
"""

import json
from pathlib import Path

import duckdb
import pytest

from centreline_fixtures import intersection_row, segment_row, write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_signals import STUDY_AREA, signal_row, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import tmc_row, write_tmc
from traffic_sim.examples import examples
from traffic_sim.pipeline import build

X0, Y0 = -79.37, 43.65
NODES = {
    "3001": (X0, Y0),  # A
    "3002": (X0, Y0 + 0.002),  # B
    "3003": (X0, Y0 + 0.004),  # C
    "3004": (X0, Y0 + 0.006),  # D
    "3005": (X0 + 0.001, Y0 + 0.006),  # R
    "3006": (X0 + 0.001, Y0),  # Q
    "3011": (X0 + 0.01, Y0),  # L1
    "3012": (X0 + 0.01, Y0 + 0.002),  # L2
    "3013": (X0 + 0.011, Y0 + 0.002),  # Z
    "3021": (X0 + 0.02, Y0),  # K1
    "3022": (X0 + 0.02, Y0 + 0.002),  # K2
}
A, B, C, D, L1, L2, K1 = 3001, 3002, 3003, 3004, 3011, 3012, 3021
ROW_KM = 0.2224  # 0.002 degrees of latitude


def road(segment_id: str, name: str, a: str, b: str, code: str, desc: str) -> dict:
    return segment_row(segment_id, name, a, b, "", "", code, desc,
                       [list(NODES[a]), list(NODES[b])])  # fmt: skip


SEGMENTS = [
    road("31", "Main St", "3001", "3002", "201200", "Major Arterial"),
    road("32", "Main St", "3002", "3003", "201200", "Major Arterial"),
    road("33", "Main St", "3003", "3004", "201200", "Major Arterial"),
    road("34", "Main Ramp", "3004", "3005", "201101", "Expressway Ramp"),
    road("35", "Express Hwy", "3005", "3006", "201100", "Expressway"),
    road("41", "Local St", "3011", "3012", "201500", "Local"),
    road("42", "Express Hwy", "3012", "3013", "201100", "Expressway"),
    road("51", "Island St", "3021", "3022", "201500", "Local"),
]
INTERSECTIONS = [
    intersection_row(cid, f"{cid}1", f"Node {cid}", "MJRSL", "", "1", "", lon, lat)
    for cid, (lon, lat) in NODES.items()
]


def signal(px: str, cid: int, activated: str) -> dict:
    lon, lat = NODES[str(cid)]
    row = signal_row(px, lon, lat, "TransSuite", "SA1", node_id=str(cid))
    row["ACTIVATIONDATE"] = f"{activated}T00:00:00"
    return row


def count(count_id: str, day: str, cid: int) -> dict:
    lon, lat = NODES[str(cid)]
    return {"count_id": count_id, "count_date": day, "location_name": count_id,
            "longitude": str(lon), "latitude": str(lat), "centreline_type": "2",
            "centreline_id": str(cid), "px": ""}  # fmt: skip


def hour(c: dict) -> list[dict]:
    bins = [("08:00", "08:15"), ("08:15", "08:30"), ("08:30", "08:45"),
            ("08:45", "09:00")]  # fmt: skip
    return [tmc_row(c, start, end, n_appr_cars_t=10) for start, end in bins]


COUNTS = {
    "1": ("2019-05-07", A),
    "2": ("2022-05-03", A),
    "3": ("2019-05-07", C),
    "4": ("2022-05-03", C),
    "5": ("2019-05-07", L1),
    "6": ("2019-05-07", L2),
    "7": ("2019-05-07", K1),
}


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp_path = tmp_path_factory.mktemp("access")
    study_area = tmp_path / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir, raw_dir = tmp_path / "data", tmp_path / "data" / "raw"
    write_signals(raw_dir, [signal("0031", D, "1990-05-01"),
                            signal("0032", B, "2021-01-01")])  # fmt: skip
    write_centreline(raw_dir, segments=SEGMENTS, intersections=INTERSECTIONS)
    rows = [row for i, (day, cid) in COUNTS.items() for row in hour(count(i, day, cid))]
    write_tmc(raw_dir, "tmc_raw_data_2010_2019.csv", "2026-11-21", rows)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir, [("1", "Union Station - Subway Platform", -79.38, 43.645)])
    build(raw_dir, data_dir, study_area=study_area)
    examples(data_dir, tmp_path / "examples")
    return tmp_path / "examples" / "examples.parquet"


def feature(made: Path, count_id: int, approach: str, column: str):
    [(value,)] = duckdb.connect().execute(f"""
        SELECT DISTINCT {column} FROM '{made}'
        WHERE count_id = {count_id} AND approach = '{approach}'
        """).fetchall()
    return value


def test_ramp_distance_is_by_road_not_as_the_crow_flies(made: Path) -> None:
    # Up Main St to the ramp at D (3 rows), not 80 m across to the expressway.
    assert feature(made, 1, "N", "expressway_ramp_km") == pytest.approx(
        3 * ROW_KM, rel=0.01
    )
    assert feature(made, 3, "N", "expressway_ramp_km") == pytest.approx(
        ROW_KM, rel=0.01
    )


def test_an_expressway_meeting_a_street_is_an_access_point(made: Path) -> None:
    assert feature(made, 6, "N", "expressway_ramp_km") == 0
    assert feature(made, 5, "N", "expressway_ramp_km") == pytest.approx(
        ROW_KM, rel=0.01
    )


def test_no_ramp_reachable_leaves_the_distance_unknown(made: Path) -> None:
    assert feature(made, 7, "N", "expressway_ramp_km") is None


def test_next_signal_is_the_nearest_one_up_the_approach(made: Path) -> None:
    # From C: north along Main St to D's signal.
    assert feature(made, 3, "N", "next_signal_km") == pytest.approx(ROW_KM, rel=0.01)
    # From A, 2022: B's signal, the nearer of B and D.
    assert feature(made, 2, "N", "next_signal_km") == pytest.approx(ROW_KM, rel=0.01)
    # Its source's date, for the leak audit.
    assert str(feature(made, 2, "N", "next_signal_activated")) == "2021-01-01"


def test_next_signal_uses_signals_active_on_the_count_date(made: Path) -> None:
    # 2019: B's signal didn't exist yet, so from A the next one is D's.
    assert feature(made, 1, "N", "next_signal_km") == pytest.approx(
        3 * ROW_KM, rel=0.01
    )
    # From C going south: B's signal in 2022; in 2019 none (A has no signal).
    assert feature(made, 4, "S", "next_signal_km") == pytest.approx(ROW_KM, rel=0.01)
    assert feature(made, 3, "S", "next_signal_km") is None


def test_no_leg_on_an_approach_leaves_the_next_signal_unknown(made: Path) -> None:
    assert feature(made, 1, "E", "next_signal_km") is None
