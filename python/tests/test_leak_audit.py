"""Leak audit seam tests: ``scripts/leak_audit.py``'s ``main`` on a small real
examples table (the bike lane world's), its part 2b columns filled by hand so
that every check passes, then one column made to leak at a time.
"""

import runpy
from datetime import date
from pathlib import Path

import duckdb
import pytest
import yaml

from test_examples_bike_lanes import write_world
from traffic_sim.model_config import NOT_FEATURES
from traffic_sim.split import Split

SCRIPT = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "scripts" / "leak_audit.py")
)
SPLIT = Split(
    seed=1, location_share=0.25, cut_off=date(2022, 1, 1), validation_share=0.1,
    validation_cut_off=date(2019, 1, 1), drawn=date(2026, 12, 4), provenance=[],
    location_test_ids=[998], validation_ids=[999],
)  # fmt: skip
# Examples columns that are sources or identifiers, not features, though a Model
# Config doesn't refuse them.
SOURCES = {
    "centreline_intersection_id", "in_study_area", "next_signal_activated",
    "turn_restriction_id", "turn_restriction_known_from",
    "right_on_red_restriction_id", "right_on_red_restriction_known_from",
    "turn_graph_known_from",
}  # fmt: skip
CLEAN = {
    "businesses_500m": "3",
    "businesses_snapshot_date": "make_date(year, 1, 1)",
    "census_year": "CASE WHEN year >= 2017 THEN 2016 WHEN year >= 2012 THEN 2011 END",
    "census_block_population": "CASE WHEN year >= 2012 THEN 100 END",
    "census_block_density": "CASE WHEN year >= 2012 THEN 5000.0 END",
    "floor_space_500m_m2": "CASE WHEN year >= 2017 THEN 100.0 END",
    "floor_space_snapshot_date": (
        "CASE WHEN year >= 2017 THEN make_date(year - 1, 11, 15) END"
    ),
    "ttc_surface_trips": "4",
    "ttc_timetable_date": "make_date(year, 5, 1)",
    "midblock_approach_volume": "50.0",
    "midblock_approach_count_date": "count_date - 1",
    "midblock_exit_volume": "40.0",
    "midblock_exit_count_date": "count_date - 1",
    "temperature_c": "20.0",
    "rain_or_snow_falling": "false",
    "rain_mm": "0.0",
    "snow_on_ground_cm": "0.0",
}


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return write_world(tmp_path_factory.mktemp("leak_audit"))


def run_audit(world: Path, weather_mart: bool = True, **leaks: str) -> int:
    """The audit's exit code with ``leaks``' columns set to those values in
    place of ``CLEAN``'s. The weather mart keeps the clean weather."""
    folder = world.parent
    (folder / "split.yaml").write_text(SPLIT.model_dump_json())  # JSON is YAML
    columns = duckdb.sql(f"SELECT * FROM '{world}'").columns
    (folder / "config.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "audited",
                "model": "lightgbm",
                "features": [c for c in columns if c not in NOT_FEATURES | SOURCES],
                "seed": 1,
                "split": "split.yaml",
            }
        )
    )
    weather = [
        "temperature_c",
        "rain_or_snow_falling",
        "rain_mm",
        "snow_on_ground_cm",
    ]
    duckdb.sql(f"""COPY (
        SELECT DISTINCT count_date + to_hours(hour) AS hour_start,
            {", ".join(f"{CLEAN[c]} AS {c}" for c in weather)}
        FROM '{world}') TO '{folder / "weather_hourly.parquet"}'""")
    if not weather_mart:
        (folder / "weather_hourly.parquet").unlink()
    values = ", ".join(f"({v}) AS {c}" for c, v in (CLEAN | leaks).items())
    audited = folder / "audited.parquet"
    duckdb.sql(
        f"COPY (SELECT * REPLACE ({values}) FROM '{world}') TO '{audited}'"
        " (FORMAT parquet)"
    )
    return SCRIPT["main"](audited, folder / "config.yaml")


def test_a_clean_table_passes_with_every_feature_audited(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Every examples column that can be a feature is in the config here, so a
    # feature added without an audit entry fails this test.
    assert run_audit(world) == 0, capsys.readouterr().out
    printed = capsys.readouterr().out
    assert "NOT AUDITED" not in printed
    assert "all checks pass" in printed


def test_weather_without_a_weather_mart_fails(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_audit(world, weather_mart=False) == 1
    assert "FAIL (a) weather" in capsys.readouterr().out
    blank = {c: f"NULL::{t}" for c, t in [
        ("temperature_c", "DOUBLE"), ("rain_or_snow_falling", "BOOLEAN"),
        ("rain_mm", "DOUBLE"), ("snow_on_ground_cm", "DOUBLE")]}  # fmt: skip
    assert run_audit(world, weather_mart=False, **blank) == 0


@pytest.mark.parametrize(
    ("leaks", "check"),
    [
        ({"businesses_snapshot_date": "count_date + 1"}, "businesses snapshot"),
        ({"businesses_snapshot_date": "NULL::DATE"}, "businesses snapshot"),
        # 2011's census day is 10 May 2011: after the counts of 2000 to 2009.
        ({"census_year": "2011", "census_block_population": "100"}, "census day"),
        ({"census_year": "2011", "census_block_density": "9.5"}, "census day"),
        ({"census_year": "NULL::INTEGER"}, "census day"),
        ({"floor_space_snapshot_date": "count_date + 1"}, "massing snapshot"),
        ({"ttc_timetable_date": "count_date + 1"}, "TTC timetable"),
        ({"bike_facility_known_from": "year"}, "bike facility"),
        ({"bike_facility_known_from": "NULL::INTEGER"}, "bike facility"),
        ({"midblock_approach_count_date": "count_date"}, "midblock count"),
        ({"midblock_exit_count_date": "NULL::DATE"}, "midblock count"),
        (
            {
                "far_side_neighbour_volume": "30.0",
                "far_side_neighbour_count_date": "count_date",
            },
            "far_side neighbour missing",
        ),
        (
            {
                "refit_left_neighbour_volume": "30.0",
                "refit_left_neighbour_count_date": "NULL::DATE",
            },
            "refit_left neighbour missing",
        ),
        (
            {
                "right_neighbour_volume": "30.0",
                "right_neighbour_id": "999",
                "right_neighbour_count_date": "count_date - 1",
            },
            "right neighbour at a held-out",
        ),
        (
            {
                "refit_far_side_neighbour_volume": "30.0",
                "refit_far_side_neighbour_id": "998",
                "refit_far_side_neighbour_count_date": "count_date - 1",
            },
            "refit_far_side neighbour at a held-out",
        ),
        ({"temperature_c": "21.0"}, "weather"),
        ({"rain_or_snow_falling": "true"}, "weather"),
        ({"rain_mm": "1.5"}, "weather"),
        ({"snow_on_ground_cm": "4.0"}, "weather"),
    ],
)
def test_a_value_from_after_the_count_fails_its_check(
    world: Path, capsys: pytest.CaptureFixture[str], leaks: dict, check: str
) -> None:
    assert run_audit(world, **leaks) == 1
    failed = [
        line
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("FAIL ")
    ]
    assert len(failed) == 1 and check in failed[0], failed
