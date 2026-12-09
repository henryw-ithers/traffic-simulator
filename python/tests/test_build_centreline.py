"""Build seam tests for the Centreline and signal matching (issue #3).

Fixtures are hand-made raw files that mirror the City's published layouts.
Tests call ``build`` and read the output Parquet back through DuckDB.
"""

import shutil
from datetime import date
from pathlib import Path

import pytest

from centreline_fixtures import INTERSECTIONS_HEADER, SEGMENTS_HEADER, write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_signals import query, signal_row, study_area, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import write_tmc_fixture
from traffic_sim.pipeline import build
from traffic_sim.raw import BuildError

__all__ = ["study_area"]  # the fixture, re-used from the signals tests


FIXTURE_SIGNALS = [
    signal_row("0002", -79.37, 43.65, "TransSuite", "SA1", node_id="100"),
    signal_row("0450", -79.35, 43.69, "SCOOT", "FT", node_id="200"),
    # A NODE_ID that isn't in the Intersection File; it falls back to the
    # nearest intersection, 300, at the same point.
    signal_row("3000", -79.50, 43.75, "TransSuite", "SA2", node_id="999"),
    # A pedestrian signal with no NODE_ID, far from any intersection.
    signal_row("1500", -79.36, 43.66, "TransSuite", "PA - MPS", node_id=""),
]


@pytest.fixture
def built(tmp_path: Path, study_area: Path) -> Path:
    raw_dir = tmp_path / "raw"
    write_signals(raw_dir, FIXTURE_SIGNALS)
    write_centreline(raw_dir)
    write_tmc_fixture(raw_dir)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir)
    out_dir = tmp_path / "out"
    build(raw_dir, out_dir, study_area=study_area)
    return out_dir


def test_staged_intersections_have_one_row_per_intersection(built: Path) -> None:
    rows = query(f"""
        SELECT centreline_intersection_id, intersection_name, classification,
               number_of_elevations,
               round(ST_X(location), 2), round(ST_Y(location), 2)
        FROM '{built / "staged" / "centreline_intersections.parquet"}'
        ORDER BY centreline_intersection_id
        """)
    assert rows == [
        (100, "Jarvis St / Front St E", "Major-Single Level", 1, -79.37, 43.65),
        (200, "Bayview Ave / Pottery Rd", "Minor-Multi Level", 2, -79.35, 43.69),
        (300, "Steeles Ave W / Keele St", "Major-Single Level", 1, -79.5, 43.75),
    ]


def test_staged_segments_are_typed(built: Path) -> None:
    rows = query(f"""
        SELECT centreline_segment_id, street_name, from_intersection_id,
               to_intersection_id, road_class, road_class_code, oneway_dir_code,
               ST_GeometryType(geometry), ST_NPoints(geometry)
        FROM '{built / "staged" / "centreline_segments.parquet"}'
        ORDER BY centreline_segment_id
        """)
    assert rows == [
        (
            1001,
            "Jarvis St",
            100,
            200,
            "Major Arterial",
            201200,
            1,
            "MULTILINESTRING",
            2,
        ),
        (1002, "Waterfront Trl", 200, 300, "Trail", 204001, None, "MULTILINESTRING", 2),
    ]


def test_intersections_mart_flags_study_area(built: Path) -> None:
    rows = query(f"""
        SELECT centreline_intersection_id, in_study_area
        FROM '{built / "marts" / "centreline_intersections.parquet"}'
        ORDER BY centreline_intersection_id
        """)
    assert rows == [(100, True), (200, True), (300, False)]


def test_signals_mart_carries_matched_intersection_id(built: Path) -> None:
    # Unmatched signals stay in the mart, with a null ID.
    rows = query(f"""
        SELECT px, centreline_intersection_id
        FROM '{built / "marts" / "signals.parquet"}'
        ORDER BY px
        """)
    assert rows == [(2, 100), (450, 200), (1500, None), (3000, 300)]


def test_unmatched_signals_are_reported(built: Path) -> None:
    rows = query(f"""
        SELECT px, signal_node_id, reason
        FROM '{built / "marts" / "unmatched_signals.parquet"}'
        ORDER BY px
        """)
    assert rows == [(1500, None, "beyond_tolerance")]


@pytest.mark.parametrize(
    ("table", "datasets"),
    [
        ("staged/centreline_segments.parquet", ["toronto-centreline-tcl"]),
        (
            "staged/centreline_intersections.parquet",
            ["intersection-file-city-of-toronto"],
        ),
        (
            "marts/centreline_intersections.parquet",
            ["intersection-file-city-of-toronto"],
        ),
        (
            "marts/unmatched_signals.parquet",
            ["intersection-file-city-of-toronto", "traffic-signals-tabular"],
        ),
    ],
)
def test_tables_record_provenance(built: Path, table: str, datasets: list) -> None:
    rows = query(f"""
        SELECT DISTINCT unnest(provenance, recursive := true)
        FROM '{built / table}'
        ORDER BY ALL
        """)
    assert rows == [(dataset, date(2026, 11, 20)) for dataset in datasets]


@pytest.mark.parametrize(
    "package", ["toronto-centreline-tcl", "intersection-file-city-of-toronto"]
)
def test_missing_centreline_file_fails_clearly(
    tmp_path: Path, study_area: Path, package: str
) -> None:
    raw_dir = tmp_path / "raw"
    write_signals(raw_dir, FIXTURE_SIGNALS)
    write_centreline(raw_dir)
    shutil.rmtree(raw_dir / package)
    with pytest.raises(BuildError, match=package):
        build(raw_dir, tmp_path / "out", study_area=study_area)


def test_missing_centreline_column_fails_clearly(
    tmp_path: Path, study_area: Path
) -> None:
    raw_dir = tmp_path / "raw"
    write_signals(raw_dir, FIXTURE_SIGNALS)
    write_centreline(
        raw_dir,
        segments_header=[c for c in SEGMENTS_HEADER if c != "ONEWAY_DIR_CODE"],
        intersections_header=[
            c for c in INTERSECTIONS_HEADER if c != "INTERSECTION_DESC"
        ],
    )
    with pytest.raises(BuildError, match="ONEWAY_DIR_CODE"):
        build(raw_dir, tmp_path / "out", study_area=study_area)
