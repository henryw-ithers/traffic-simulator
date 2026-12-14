"""Build seam tests for staging the Traffic Signal Timing snapshots (issue #6).

Fixtures are hand-made ZIPs in the City's published layout. Tests call
``build`` and read the output Parquet back through DuckDB.
"""

from datetime import date, datetime
from pathlib import Path

import pytest

from centreline_fixtures import write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_signals import FIXTURE_SIGNALS, query, study_area, write_signals
from timing_fixtures import (
    TIMING_HEADER,
    TIMING_PACKAGE,
    timing_row,
    timing_zip,
    write_timing_fixture,
)
from tmc_fixtures import write_tmc_fixture
from traffic_sim.pipeline import build
from traffic_sim.raw import BuildError

__all__ = ["study_area"]  # the fixture, re-used from the signals tests


def write_other_sources(raw_dir: Path) -> None:
    write_signals(raw_dir, FIXTURE_SIGNALS)
    write_centreline(raw_dir)
    write_tmc_fixture(raw_dir)


@pytest.fixture
def built(tmp_path: Path, study_area: Path) -> Path:
    raw_dir = tmp_path / "raw"
    write_other_sources(raw_dir)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir)
    # A later snapshot after the City refreshed the feed.
    refreshed = [timing_row("137", "2", "2026-12-05T14:00:00Z", "Begin Green")]
    write_timing_fixture(raw_dir, "2026-12-05", timing_zip(refreshed))
    out_dir = tmp_path / "out"
    build(raw_dir, out_dir, study_area=study_area)
    return out_dir


def utc(*args: int) -> datetime:
    return datetime(*args)


def test_phase_events_keep_every_snapshot(built: Path) -> None:
    rows = query(f"""
        SELECT px, phase, phase_status, event_time_utc, event_date, snapshot_date
        FROM '{built / "staged" / "phase_events.parquet"}'
        ORDER BY snapshot_date, px
        """)
    assert rows == [
        # 02:30 UTC on 2024-06-21 is the evening of 2024-06-20 in Toronto.
        (
            26,
            5,
            "Green Termination",
            utc(2024, 6, 21, 2, 30),
            date(2024, 6, 20),
            date(2026, 9, 4),
        ),
        (
            137,
            6,
            "End Yellow Clearance",
            utc(2024, 6, 20, 13, 13, 59),
            date(2024, 6, 20),
            date(2026, 9, 4),
        ),
        (
            137,
            2,
            "Begin Green",
            utc(2026, 12, 5, 14),
            date(2026, 12, 5),
            date(2026, 12, 5),
        ),
    ]


def test_phase_events_record_provenance(built: Path) -> None:
    rows = query(f"""
        SELECT DISTINCT snapshot_date, unnest(provenance, recursive := true)
        FROM '{built / "staged" / "phase_events.parquet"}'
        ORDER BY ALL
        """)
    assert rows == [
        (date(2026, 9, 4), TIMING_PACKAGE, date(2026, 9, 4)),
        (date(2026, 12, 5), TIMING_PACKAGE, date(2026, 12, 5)),
    ]


def test_missing_timing_snapshot_fails_clearly(
    tmp_path: Path, study_area: Path
) -> None:
    raw_dir = tmp_path / "raw"
    write_other_sources(raw_dir)
    with pytest.raises(BuildError, match=TIMING_PACKAGE):
        build(raw_dir, tmp_path / "out", study_area=study_area)


def test_missing_timing_column_fails_clearly(tmp_path: Path, study_area: Path) -> None:
    raw_dir = tmp_path / "raw"
    write_other_sources(raw_dir)
    header = [column for column in TIMING_HEADER if column != "PHASE_STATUS_TEXT"]
    write_timing_fixture(raw_dir, payload=timing_zip(header=header))
    with pytest.raises(BuildError, match="PHASE_STATUS_TEXT"):
        build(raw_dir, tmp_path / "out", study_area=study_area)
