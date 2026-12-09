"""Build seam tests for the layout history (issue #7, ADR-0013).

Intersection 100 has a Construction Period from 2012-01-01 to 2020-12-31 and a
layout change on 2021-06-01. Intersection 300 has no history.
"""

import json
from pathlib import Path

import duckdb
import pytest
import yaml

from centreline_fixtures import intersection_row, write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_signals import STUDY_AREA, signal_row, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import tmc_row, write_tmc
from traffic_sim.pipeline import build
from traffic_sim.raw import BuildError

INTERSECTIONS = [
    intersection_row("100", "101", "Eglinton Ave W / Bathurst St", "MJRSL", "", "1",
                     "", -79.37, 43.65),
    intersection_row("300", "301", "Jarvis St / Front St E", "MJRSL", "", "1", "",
                     -79.36, 43.66),
]  # fmt: skip

SOURCE = {"url": "https://www.toronto.ca/example", "accessed": "2026-12-04"}
EVENTS = [
    {
        "id": "crosstown-bathurst-station",
        "kind": "construction",
        "centreline_intersection_ids": [100],
        "start": "2012-01-01",
        "end": "2020-12-31",
        "description": "Station box construction narrowed Eglinton Ave.",
        "sources": [SOURCE],
    },
    {
        "id": "crosstown-bathurst-restored",
        "kind": "layout_change",
        "centreline_intersection_ids": [100],
        "start": "2021-06-01",
        "description": "Eglinton Ave rebuilt with one fewer lane each way.",
        "sources": [SOURCE],
    },
]


def count(count_id: str, day: str, cid: str, lon: float, lat: float) -> dict:
    return {
        "count_id": count_id,
        "count_date": day,
        "location_name": f"Count {count_id}",
        "longitude": str(lon),
        "latitude": str(lat),
        "centreline_type": "2",
        "centreline_id": cid,
        "px": "",
    }


COUNTS = [
    count("1", "2010-05-04", "100", -79.37, 43.65),  # before construction
    count("2", "2015-05-05", "100", -79.37, 43.65),  # during construction
    count("3", "2020-12-31", "100", -79.37, 43.65),  # construction's last day
    count("4", "2023-05-02", "100", -79.37, 43.65),  # after the layout change
    count("5", "2023-05-02", "300", -79.36, 43.66),  # no history
]


def query(sql: str) -> list[tuple]:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    return con.execute(sql).fetchall()


def write_raw(tmp_path: Path) -> tuple[Path, Path]:
    study_area = tmp_path / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    raw_dir = tmp_path / "raw"
    write_signals(raw_dir, [signal_row("0002", -79.37, 43.65, "TransSuite", "SA1")])
    write_centreline(raw_dir, intersections=INTERSECTIONS)
    rows = [tmc_row(c, "08:00", "08:15", n_appr_cars_t=10) for c in COUNTS]
    write_tmc(raw_dir, "tmc_raw_data_2010_2019.csv", "2026-11-21", rows)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir)
    return raw_dir, study_area


def write_history(path: Path, events: list[dict]) -> Path:
    path.write_text(yaml.safe_dump(events))
    return path


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp_path = tmp_path_factory.mktemp("layout_history")
    raw_dir, study_area = write_raw(tmp_path)
    history = write_history(tmp_path / "layout_history.yaml", EVENTS)
    build(raw_dir, tmp_path / "out", study_area=study_area, layout_history=history)
    return tmp_path / "out"


@pytest.mark.parametrize("table", ["turning_volumes_15min", "turning_volumes_hourly"])
def test_turning_volumes_carry_layout_tags(built: Path, table: str) -> None:
    rows = query(f"""
        SELECT DISTINCT count_id, layout_period, during_construction,
               current_layout, layout_history_known
        FROM '{built / "marts" / table}.parquet'
        ORDER BY count_id
        """)
    assert rows == [
        (1, 0, False, False, True),
        (2, 0, True, False, True),
        (3, 0, True, False, True),
        (4, 1, False, True, True),
        (5, None, None, None, False),
    ]


def bad(**changes: object) -> list[dict]:
    return [{**EVENTS[0], **changes}, EVENTS[1]]


@pytest.mark.parametrize(
    ("events", "message"),
    [
        (bad(end="2011-12-31"), "crosstown-bathurst-station.*end.*before.*start"),
        (bad(centreline_intersection_ids=[100, 999]), "999"),
        (bad(id="crosstown-bathurst-restored"), "repeat.*crosstown-bathurst-restored"),
        (bad(sources=[]), "crosstown-bathurst-station.*source"),
        (bad(kind="closure"), "kind"),
    ],
)
def test_invalid_layout_history_fails_build(
    tmp_path: Path, events: list[dict], message: str
) -> None:
    raw_dir, study_area = write_raw(tmp_path)
    history = write_history(tmp_path / "layout_history.yaml", events)
    with pytest.raises(BuildError, match=message):
        build(raw_dir, tmp_path / "out", study_area=study_area, layout_history=history)
