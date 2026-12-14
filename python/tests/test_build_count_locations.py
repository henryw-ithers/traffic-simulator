"""Build seam tests for matching TMC count locations to the Centreline (issue #5).

Fixture coordinates are offsets from Centreline intersections: at Toronto's
latitude 0.00009 degrees of latitude is 10 m, so expected distances are
hand-computed from the offsets below.
"""

import json
from datetime import date
from pathlib import Path

import duckdb
import pytest

from centreline_fixtures import intersection_row, write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_signals import STUDY_AREA, signal_row, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import TMC_PACKAGE, tmc_row, write_tmc
from traffic_sim.pipeline import build

INTERSECTIONS = [
    intersection_row("100", "101", "Jarvis St / Front St E", "MJRSL", "", "1", "",
                     -79.37, 43.65),
    intersection_row("200", "201", "Bayview Ave / Pottery Rd", "MJRSL", "", "1", "",
                     -79.35, 43.69),
    intersection_row("300", "301", "Steeles Ave W / Keele St", "MJRSL", "", "1", "",
                     -79.50, 43.75),
    # Two intersections 16 m apart, e.g. offset legs.
    intersection_row("400", "401", "Queen St E / Leslie St", "MJRSL", "", "1", "",
                     -79.33, 43.62),
    intersection_row("410", "411", "Queen St E / Leslie St S", "MJRSL", "", "1", "",
                     -79.3302, 43.62),
]  # fmt: skip

SIGNALS = [
    signal_row("0002", -79.37, 43.65, "TransSuite", "SA1", node_id="100"),
    # An intersection pedestrian signal, not a full traffic signal.
    signal_row("0007", -79.35, 43.69, "TransSuite", "PA - IPS", node_id="200"),
    signal_row("3000", -79.50, 43.75, "SCATS", "SA2", node_id="300"),
]


def count(count_id: str, ctype: str, cid: str, lon: float, lat: float) -> dict:
    return {
        "count_id": count_id,
        "count_date": "2023-05-02",
        "location_name": f"Count {count_id}",
        "longitude": str(lon),
        "latitude": str(lat),
        "centreline_type": ctype,
        "centreline_id": cid,
        "px": "",
    }


COUNTS = [
    count("1", "2", "100", -79.37, 43.65009),  # by ID, 10 m off
    count("2", "2", "", -79.50, 43.75018),  # no ID, 20 m from 300
    count("3", "2", "999", -79.35, 43.690225),  # retired ID, 25 m from 200
    count("4", "2", "", -79.37, 43.65045),  # no ID, 50 m from 100
    count("5", "2", "", -79.3301, 43.62),  # no ID, 8 m from both 400 and 410
    count("6", "1", "1001", -79.36, 43.67),  # on a segment, midblock
]


def query(sql: str) -> list[tuple]:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    return con.execute(sql).fetchall()


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp_path = tmp_path_factory.mktemp("count_locations")
    study_area = tmp_path / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    raw_dir = tmp_path / "raw"
    write_signals(raw_dir, SIGNALS)
    write_centreline(raw_dir, intersections=INTERSECTIONS)
    rows = [tmc_row(c, "08:00", "08:15", n_appr_cars_t=10) for c in COUNTS]
    write_tmc(raw_dir, "tmc_raw_data_2020_2029.csv", "2026-11-21", rows)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir)
    build(raw_dir, tmp_path / "out", study_area=study_area)
    return tmp_path / "out"


def test_count_locations_match_by_id_or_nearest_with_full_signal_px(
    built: Path,
) -> None:
    rows = query(f"""
        SELECT location_name, centreline_intersection_id, px, match_method,
               round(match_distance_m)
        FROM '{built / "marts" / "count_locations.parquet"}'
        ORDER BY location_name
        """)
    assert rows == [
        ("Count 1", 100, 2, "centreline_id", 10),
        ("Count 2", 300, 3000, "nearest", 20),
        ("Count 3", 200, None, "nearest", 25),  # PA - IPS gives no PX number
    ]


def test_unmatched_count_locations_have_a_reason(built: Path) -> None:
    rows = query(f"""
        SELECT location_name, reason, round(nearest_distance_m)
        FROM '{built / "marts" / "unmatched_count_locations.parquet"}'
        ORDER BY location_name
        """)
    assert rows == [
        ("Count 4", "beyond_tolerance", 50),
        ("Count 5", "ambiguous", 8),
        ("Count 6", "midblock", None),
    ]


@pytest.mark.parametrize("table", ["turning_volumes_15min", "turning_volumes_hourly"])
def test_turning_volumes_carry_the_match(built: Path, table: str) -> None:
    rows = query(f"""
        SELECT count_id, centreline_intersection_id, px
        FROM '{built / "marts" / table}.parquet'
        WHERE approach = 'N' AND movement = 'through'
        ORDER BY count_id
        """)
    assert rows == [
        (1, 100, 2),
        (2, 300, 3000),
        (3, 200, None),
        (4, None, None),
        (5, None, None),
        (6, None, None),
    ]


@pytest.mark.parametrize(
    "table",
    [
        "count_locations",
        "unmatched_count_locations",
        "turning_volumes_15min",
        "turning_volumes_hourly",
    ],
)
def test_count_location_tables_record_provenance(built: Path, table: str) -> None:
    rows = query(f"""
        SELECT DISTINCT unnest(provenance, recursive := true) AS p
        FROM '{built / "marts" / table}.parquet'
        ORDER BY ALL
        """)
    assert rows == [
        ("intersection-file-city-of-toronto", date(2026, 11, 20)),
        ("traffic-signals-tabular", date(2026, 11, 20)),
        (TMC_PACKAGE, date(2026, 11, 21)),
    ]
