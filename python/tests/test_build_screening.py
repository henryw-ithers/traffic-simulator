"""Build seam tests for the Simulation Area screening fields (issue #8, ADR-0014).

The newest count in the fixture is 2023-05-02, so ``layout_assumed`` accepts a
latest count on or after 2018-05-02.

- Intersection 100: layout change on 2021-06-01, counts before and after it.
- Intersection 500: layout change on 2021-06-01, counts only before it.
- Intersection 300: no history, latest count 2018-05-02 (exactly 5 years).
- Intersection 400: no history, latest count 2018-05-01 (a day too old).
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

SCREENING_QUERY = (
    Path(__file__).resolve().parents[2] / "docs" / "queries" / "screening.sql"
)

INTERSECTIONS = [
    intersection_row(cid, f"{cid}1", f"Intersection {cid}", "MJRSL", "", "1", "",
                     lon, 43.65)
    for cid, lon in [("100", -79.37), ("300", -79.36), ("400", -79.35),
                     ("500", -79.34)]
]  # fmt: skip

SOURCE = {"url": "https://www.toronto.ca/example", "accessed": "2026-12-04"}
EVENTS = [
    {
        "id": "rebuild",
        "kind": "layout_change",
        "centreline_intersection_ids": [100, 500],
        "start": "2021-06-01",
        "description": "Rebuilt with one fewer lane each way.",
        "sources": [SOURCE],
    }
]


def count(count_id: str, day: str, cid: str, lon: float) -> dict:
    return {
        "count_id": count_id,
        "count_date": day,
        "location_name": f"Count {count_id}",
        "longitude": str(lon),
        "latitude": "43.65",
        "centreline_type": "2",
        "centreline_id": cid,
        "px": "",
    }


COUNTS = [
    count("1", "2010-05-04", "100", -79.37),  # before the layout change
    count("2", "2022-05-03", "100", -79.37),  # under the current layout
    count("3", "2023-05-02", "100", -79.37),  # latest, and the newest in the data
    count("4", "2019-05-07", "500", -79.34),  # before the layout change
    count("5", "2015-05-05", "300", -79.36),
    count("6", "2018-05-02", "300", -79.36),
    count("7", "2018-05-01", "400", -79.35),
]

SIGNALS = [
    signal_row("0002", -79.37, 43.65, "TransSuite", "SA1", node_id="100"),
    signal_row("0003", -79.34, 43.65, "TransSuite", "SA1", node_id="500"),
    signal_row("0004", -79.36, 43.65, "TransSuite", "SA2", node_id="300"),
    signal_row("0005", -79.35, 43.65, "TransSuite", "FXT", node_id="400"),
    signal_row("0007", -79.37, 43.65, "SCATS", "SA1", node_id="100"),  # adaptive
    signal_row("0008", -79.37, 43.65, "TransSuite", "PA - IPS", node_id="100"),
    signal_row("0009", -79.45, 43.65, "TransSuite", "SA1", node_id="100"),  # outside
]


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build into ``<tmp>/data``, the layout the documented query expects."""
    tmp_path = tmp_path_factory.mktemp("screening")
    study_area = tmp_path / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    raw_dir = tmp_path / "raw"
    write_signals(raw_dir, SIGNALS)
    write_centreline(raw_dir, intersections=INTERSECTIONS)
    rows = [tmc_row(c, "08:00", "08:15", n_appr_cars_t=10) for c in COUNTS]
    write_tmc(raw_dir, "tmc_raw_data_2010_2019.csv", "2026-11-21", rows)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir)
    history = tmp_path / "layout_history.yaml"
    history.write_text(yaml.safe_dump(EVENTS))
    build(raw_dir, tmp_path / "data", study_area=study_area, layout_history=history)
    return tmp_path


def test_signals_mart_has_screening_fields(built: Path) -> None:
    rows = duckdb.sql(f"""
        SELECT px, CAST(latest_current_layout_count_date AS VARCHAR),
            layout_assumed
        FROM '{built / "data" / "marts" / "signals.parquet"}'
        WHERE px <= 5
        ORDER BY px
        """).fetchall()
    assert rows == [
        (2, "2023-05-02", False),  # a qualifying count
        (3, None, False),  # only counts before its current layout
        (4, None, True),  # no history, latest count exactly 5 years old
        (5, None, False),  # no history, latest count too old
    ]


def test_signals_mart_provenance_includes_tmc(built: Path) -> None:
    [(provenance,)] = duckdb.sql(f"""
        SELECT any_value(provenance)
        FROM '{built / "data" / "marts" / "signals.parquet"}'
        """).fetchall()
    assert "traffic-volumes-at-intersections-for-all-modes" in str(provenance)


def test_screening_query_lists_passing_study_area_full_signals(
    built: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(built)  # the query reads data/marts/ relative to the repo root
    rel = duckdb.sql(SCREENING_QUERY.read_text())
    rows = [row[:2] for row in rel.fetchall()]
    assert rel.columns[:2] == ["px", "layout_assumed"]
    assert rows == [(2, False), (4, True)]
