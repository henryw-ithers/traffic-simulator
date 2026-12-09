"""Build seam tests for matching signals to Centreline intersections (issue #6, Q24).

Signals match by NODE_ID first. A signal that isn't midblock and whose NODE_ID
is missing or retired falls back to the nearest intersection, with the same
rules as count locations. At Toronto's latitude 0.00009 degrees of latitude is
10 m, so expected distances are hand-computed from the offsets below.
"""

import json
from pathlib import Path

import pytest

from centreline_fixtures import write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_count_locations import INTERSECTIONS
from test_build_signals import STUDY_AREA, query, signal_row, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import write_tmc_fixture
from traffic_sim.pipeline import build


def midblock(row: dict[str, str]) -> dict[str, str]:
    return {**row, "MIDBLOCK_ROUTE": "JARVIS ST N OF FRONT ST E"}


SIGNALS = [
    signal_row("0002", -79.37, 43.65, "TransSuite", "SA1", node_id="100"),
    # No NODE_ID, 20 m from 300.
    signal_row("0010", -79.50, 43.75018, "TransSuite", "SA1", node_id=""),
    # A retired NODE_ID, 25 m from 200.
    signal_row("0011", -79.35, 43.690225, "TransSuite", "FT", node_id="999"),
    # Midblock with no NODE_ID: not snapped, though 10 m from 100.
    midblock(signal_row("0012", -79.37, 43.65009, "", "PA - MPS", node_id="")),
    # No NODE_ID, 8 m from both 400 and 410.
    signal_row("0013", -79.3301, 43.62, "TransSuite", "SA1", node_id=""),
    # No NODE_ID, 50 m from 100.
    signal_row("0014", -79.37, 43.65045, "TransSuite", "SA1", node_id=""),
]  # fmt: skip


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp_path = tmp_path_factory.mktemp("signal_matching")
    study_area = tmp_path / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    raw_dir = tmp_path / "raw"
    write_signals(raw_dir, SIGNALS)
    write_centreline(raw_dir, intersections=INTERSECTIONS)
    write_tmc_fixture(raw_dir)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir)
    build(raw_dir, tmp_path / "out", study_area=study_area)
    return tmp_path / "out"


def test_signals_match_by_node_id_or_nearest_intersection(built: Path) -> None:
    rows = query(f"""
        SELECT px, centreline_intersection_id, match_method,
               round(match_distance_m)
        FROM '{built / "marts" / "signals.parquet"}'
        ORDER BY px
        """)
    assert rows == [
        (2, 100, "centreline_id", 0),
        (10, 300, "nearest", 20),
        (11, 200, "nearest", 25),
        (12, None, None, None),
        (13, None, None, None),
        (14, None, None, None),
    ]


def test_unmatched_signals_have_a_reason(built: Path) -> None:
    rows = query(f"""
        SELECT px, signal_node_id, reason, round(nearest_distance_m)
        FROM '{built / "marts" / "unmatched_signals.parquet"}'
        ORDER BY px
        """)
    assert rows == [
        (12, None, "midblock", None),
        (13, None, "ambiguous", 8),
        (14, None, "beyond_tolerance", 50),
    ]
