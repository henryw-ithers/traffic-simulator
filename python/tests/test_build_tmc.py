"""Build seam tests for the Turning Movement Count history (issue #4).

Fixture: two decade files (see ``tmc_fixtures``). Expected values below are
hand-computed from those rows.
"""

import json
from datetime import date
from pathlib import Path

import duckdb
import pytest

from centreline_fixtures import write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_signals import FIXTURE_SIGNALS, STUDY_AREA, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import TMC_HEADER, TMC_PACKAGE, write_tmc_fixture
from traffic_sim.pipeline import build
from traffic_sim.raw import BuildError


def write_other_sources(raw_dir: Path) -> None:
    """``build`` needs every source's raw files, not only the TMCs."""
    write_signals(raw_dir, FIXTURE_SIGNALS)
    write_centreline(raw_dir)


def query(sql: str) -> list[tuple]:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    return con.execute(sql).fetchall()


@pytest.fixture
def study_area(tmp_path: Path) -> Path:
    path = tmp_path / "study_area.geojson"
    path.write_text(json.dumps(STUDY_AREA))
    return path


@pytest.fixture
def built(tmp_path: Path, study_area: Path) -> Path:
    raw_dir = tmp_path / "raw"
    write_other_sources(raw_dir)
    write_tmc_fixture(raw_dir)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir)
    out_dir = tmp_path / "out"
    build(raw_dir, out_dir, study_area=study_area)
    return out_dir


def test_staged_tmc_is_long_and_keeps_volume_totals(built: Path) -> None:
    rows = query(f"""
        SELECT mode, sum(volume), count(*)
        FROM '{built / "staged" / "tmc.parquet"}'
        GROUP BY mode ORDER BY mode
        """)
    # 8 wide rows; per row 12 columns per vehicle mode, 4 each for peds and bike.
    assert rows == [
        ("bike", 4, 32),
        ("bus", 3, 96),
        ("cars", 608, 96),
        ("peds", 38, 32),
        ("truck", 3, 96),
    ]


def test_hourly_volumes_sum_their_bins_and_flag_partial_hours(built: Path) -> None:
    rows = query(f"""
        SELECT count_id, hour(hour_start), approach, movement, volume,
               bins_counted, is_full_hour
        FROM '{built / "marts" / "turning_volumes_hourly.parquet"}'
        WHERE volume > 0
        ORDER BY count_id, hour_start, approach, movement
        """)
    assert rows == [
        # 07:00 has only the 07:30 and 07:45 bins: cars 73 + 80, bus 3.
        (3, 7, "N", "through", 156, 2, False),
        (3, 7, "S", "left", 2, 2, False),
        (3, 8, "N", "through", 270, 4, True),  # 90 + 60 + 70 + 50
        (3, 8, "W", "right", 5, 4, True),
        (39555, 16, "E", "through", 180, 2, False),  # 85 + 95
        (39555, 16, "S", "right", 1, 2, False),
    ]


@pytest.mark.parametrize("table", ["turning_volumes_15min", "turning_volumes_hourly"])
def test_turning_volumes_are_motor_vehicles_only(built: Path, table: str) -> None:
    # cars 608 + truck 3 + bus 3; peds and bikes excluded.
    path = built / "marts" / f"{table}.parquet"
    assert query(f"SELECT sum(volume) FROM '{path}'") == [(614,)]


def test_15min_volumes_combine_vehicle_modes(built: Path) -> None:
    rows = query(f"""
        SELECT strftime(bin_start, '%H:%M'), volume
        FROM '{built / "marts" / "turning_volumes_15min.parquet"}'
        WHERE count_id = 3 AND approach = 'N' AND movement = 'through'
        ORDER BY bin_start LIMIT 2
        """)
    assert rows == [("07:30", 73), ("07:45", 83)]  # 07:45 is cars 80 + bus 3


@pytest.mark.parametrize("table", ["turning_volumes_15min", "turning_volumes_hourly"])
def test_turning_volumes_flag_study_area(built: Path, table: str) -> None:
    rows = query(f"""
        SELECT DISTINCT count_id, in_study_area
        FROM '{built / "marts" / table}.parquet'
        ORDER BY count_id
        """)
    assert rows == [(3, True), (39555, False)]


def test_staged_tmc_records_provenance_per_source_file(built: Path) -> None:
    rows = query(f"""
        SELECT DISTINCT source_file, unnest(provenance, recursive := true)
        FROM '{built / "staged" / "tmc.parquet"}'
        ORDER BY source_file
        """)
    assert rows == [
        ("tmc_raw_data_1980_1989.csv", TMC_PACKAGE, date(2026, 11, 20)),
        ("tmc_raw_data_2020_2029.csv", TMC_PACKAGE, date(2026, 11, 21)),
    ]


@pytest.mark.parametrize("table", ["turning_volumes_15min", "turning_volumes_hourly"])
def test_turning_volumes_record_provenance(built: Path, table: str) -> None:
    rows = query(f"""
        SELECT DISTINCT count_id, unnest(provenance, recursive := true)
        FROM '{built / "marts" / table}.parquet'
        ORDER BY ALL
        """)
    # Count locations are matched to the Centreline and signals.
    joined = [
        ("intersection-file-city-of-toronto", date(2026, 11, 20)),
        ("traffic-signals-tabular", date(2026, 11, 20)),
    ]
    assert rows == [
        *[(3, *p) for p in joined],
        (3, TMC_PACKAGE, date(2026, 11, 20)),
        *[(39555, *p) for p in joined],
        (39555, TMC_PACKAGE, date(2026, 11, 21)),
    ]


def test_missing_tmc_files_fail_clearly(tmp_path: Path, study_area: Path) -> None:
    raw_dir = tmp_path / "raw"
    write_other_sources(raw_dir)
    with pytest.raises(BuildError, match="tmc_raw_data"):
        build(raw_dir, tmp_path / "out", study_area=study_area)


def test_missing_tmc_column_fails_clearly(tmp_path: Path, study_area: Path) -> None:
    raw_dir = tmp_path / "raw"
    write_other_sources(raw_dir)
    write_tmc_fixture(raw_dir, [c for c in TMC_HEADER if c != "w_appr_bus_l"])
    with pytest.raises(BuildError, match="w_appr_bus_l"):
        build(raw_dir, tmp_path / "out", study_area=study_area)


def test_new_tmc_volume_column_fails_clearly(tmp_path: Path, study_area: Path) -> None:
    # e.g. the City starts publishing U-turns; dropping them would undercount.
    raw_dir = tmp_path / "raw"
    write_other_sources(raw_dir)
    write_tmc_fixture(raw_dir, TMC_HEADER + ["n_appr_cars_u"])
    with pytest.raises(BuildError, match="n_appr_cars_u"):
        build(raw_dir, tmp_path / "out", study_area=study_area)


@pytest.mark.parametrize("table", ["turning_volumes_15min", "turning_volumes_hourly"])
def test_turning_volumes_split_out_trucks_and_buses(built: Path, table: str) -> None:
    rows = query(f"""
        SELECT approach, movement, sum(volume), sum(truck_volume), sum(bus_volume)
        FROM '{built / "marts" / table}.parquet'
        WHERE count_id = 3 AND volume > 0
        GROUP BY ALL ORDER BY ALL
        """)
    # volume = cars + truck_volume + bus_volume: N through is cars 423 + bus 3,
    # S left is the one 2-truck movement.
    assert rows == [
        ("N", "through", 426, 0, 3),
        ("S", "left", 2, 2, 0),
        ("W", "right", 5, 0, 0),
    ]
