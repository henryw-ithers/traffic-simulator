"""Coverage seam tests (issue #9): build a fixture, run ``coverage``, read its CSVs.

Every intersection and signal sits inside the fixture Study Area (lon -79.40 to
-79.30) unless noted. The newest count is 2023-05-02, so ``layout_assumed``
accepts a latest count on or after 2018-05-02.

- Intersection 100: construction 2009 to 2011, layout change on 2021-06-01.
  Counts in 2010 (during construction), 2022 and 2023.
- Intersection 500: the same layout change, one count before it (2019).
- Intersection 300: no history, latest count 2018-05-02 (layout_assumed).
- Intersection 400: no history, latest count 2018-05-01 (too old).
- Intersection 600: no history, one 2017 count published 222 m from it.
- A 2020 count with retired Centreline ID 999, nowhere near an intersection.
- A 2021 midblock count.
"""

import csv
import json
from pathlib import Path

import pytest
import yaml

import traffic_sim.coverage as coverage_module
from centreline_fixtures import intersection_row, write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_signals import STUDY_AREA, signal_row, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import tmc_row, write_tmc
from traffic_sim.coverage import (
    TABLES,
    coverage,
    date_range,
    draw_map,
    screening_sql,
)
from traffic_sim.pipeline import build, connect
from traffic_sim.raw import BuildError

INTERSECTIONS = [
    intersection_row(cid, f"{cid}1", f"Intersection {cid}", "MJRSL", "", "1", "",
                     lon, 43.65)
    for cid, lon in [("100", -79.37), ("300", -79.36), ("400", -79.35),
                     ("500", -79.34), ("600", -79.31)]
]  # fmt: skip

SOURCE = {"url": "https://www.toronto.ca/example", "accessed": "2026-12-04"}
EVENTS = [
    {
        "id": "rebuild-works",
        "kind": "construction",
        "centreline_intersection_ids": [100],
        "start": "2009-01-01",
        "end": "2011-12-31",
        "description": "Road rebuilt.",
        "sources": [SOURCE],
    },
    {
        "id": "rebuild",
        "kind": "layout_change",
        "centreline_intersection_ids": [100, 500],
        "start": "2021-06-01",
        "description": "Rebuilt with one fewer lane each way.",
        "sources": [SOURCE],
    },
]


def count(
    count_id: str, day: str, cid: str, lon: float, lat: float = 43.65, kind: str = "2"
) -> dict:
    return {
        "count_id": count_id,
        "count_date": day,
        "location_name": f"Count {count_id}",
        "longitude": str(lon),
        "latitude": str(lat),
        "centreline_type": kind,
        "centreline_id": cid,
        "px": "",
    }


COUNTS = [
    count("1", "2010-05-04", "100", -79.37),  # during construction, before layout
    count("2", "2022-05-03", "100", -79.37),
    count("3", "2023-05-02", "100", -79.37),  # the newest in the data
    count("4", "2019-05-07", "500", -79.34),  # before the layout change
    count("5", "2015-05-05", "300", -79.36),
    count("6", "2018-05-02", "300", -79.36),
    count("7", "2018-05-01", "400", -79.35),
    count("8", "2020-06-02", "999", -79.33),  # retired ID, rejected
    count("9", "2021-04-06", "1001", -79.32, kind="1"),  # midblock, rejected
    count("10", "2017-05-02", "600", -79.31, lat=43.652),  # 222 m off
]

SIGNALS = [
    signal_row("0002", -79.37, 43.65, "TransSuite", "SA1", node_id="100"),  # passes
    signal_row("0003", -79.34, 43.65, "TransSuite", "SA1", node_id="500"),
    signal_row("0004", -79.36, 43.65, "TransSuite", "SA2", node_id="300"),  # assumed
    signal_row("0005", -79.35, 43.65, "TransSuite", "FXT", node_id="400"),
    signal_row("0007", -79.37, 43.65, "SCATS", "SA1", node_id="100"),
    signal_row("0008", -79.37, 43.65, "TransSuite", "PA - IPS", node_id="100"),
    signal_row("0009", -79.45, 43.65, "TransSuite", "SA1", node_id="100"),  # outside
    signal_row("0010", -79.33, 43.65, "None", "SA1", node_id=""),  # no NODE_ID
    # NODE_ID not in the Intersection File; matched to 300 by nearest. Passes.
    signal_row("0011", -79.36, 43.65, "TransSuite", "SA1", node_id="888"),
    signal_row("0012", -79.36, 43.65, "SCOOT", "FT", node_id="300"),
]

CHECKS = (
    "checked_on,sha256,result\n"
    "2026-09-04,aaa,saved\n"
    "2026-09-05,aaa,unchanged\n"
    "2026-09-06,aaa,unchanged\n"
    "2026-10-01,bbb,saved\n"
    "2026-10-02,bbb,unchanged\n"
)


@pytest.fixture(scope="module")
def covered(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build into ``<tmp>/data`` and run coverage into ``<tmp>/coverage``."""
    tmp_path = tmp_path_factory.mktemp("coverage")
    study_area = tmp_path / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    write_signals(raw_dir, SIGNALS)
    write_centreline(raw_dir, intersections=INTERSECTIONS)
    rows = [tmc_row(c, "08:00", "08:15", n_appr_cars_t=10) for c in COUNTS]
    write_tmc(raw_dir, "tmc_raw_data_2010_2019.csv", "2026-11-21", rows)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir)
    (raw_dir / "traffic-signal-timing" / "checks.csv").write_text(CHECKS)
    history = tmp_path / "layout_history.yaml"
    history.write_text(yaml.safe_dump(EVENTS))
    build(raw_dir, data_dir, study_area=study_area, layout_history=history)
    coverage(data_dir, tmp_path / "coverage", study_area=study_area)
    return tmp_path / "coverage"


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_summary_headline_and_signal_systems(covered: Path) -> None:
    summary = {
        (row["measure"], row["group"]): row["value"]
        for row in read_csv(covered / "coverage_summary.csv")
    }
    assert summary[("study_area_signals", "")] == "8"  # PA and outside excluded
    assert summary[("screening_pass", "")] == "3"  # PX 2, 4 and 11
    assert summary[("screening_pass_layout_assumed_only", "")] == "2"
    # Shares of the 8 Study Area full traffic signals: PX 2 has a TMC under its
    # current layout; PX 4 and 11 pass via layout_assumed.
    assert summary[("screening_pass_percent", "")] == "37.5"
    assert summary[("screening_pass_current_layout", "")] == "1"
    assert summary[("screening_pass_current_layout_percent", "")] == "12.5"
    assert summary[("screening_pass_layout_assumed_only_percent", "")] == "25.0"
    assert summary[("study_area_signals_by_signal_system", "TransSuite")] == "5"
    assert summary[("study_area_signals_by_signal_system", "SCATS")] == "1"
    assert summary[("study_area_signals_by_signal_system", "SCOOT")] == "1"
    assert summary[("study_area_signals_by_signal_system", "None")] == "1"


def test_summary_counts_layout_rejects_and_timing(covered: Path) -> None:
    rows = read_csv(covered / "coverage_summary.csv")
    by_year = {
        row["group"]: row["value"]
        for row in rows
        if row["measure"] == "study_area_counts_by_year"
    }
    assert by_year == {
        "2010": "1", "2015": "1", "2017": "1", "2018": "2", "2019": "1",
        "2020": "1", "2021": "1", "2022": "1", "2023": "1",
    }  # fmt: skip
    summary = {(row["measure"], row["group"]): row["value"] for row in rows}
    assert summary[("study_area_counts", "")] == "10"
    assert summary[("study_area_counts_during_construction", "")] == "1"
    assert summary[("study_area_counts_before_current_layout", "")] == "2"
    assert summary[("study_area_counts_history_unknown", "")] == "6"
    assert summary[("study_area_count_location_rejects", "midblock")] == "1"
    assert summary[("study_area_count_location_rejects", "beyond_tolerance")] == "1"
    assert summary[("study_area_signal_rejects", "beyond_tolerance")] == "1"
    assert summary[("timing_feed_checks", "")] == "5"
    assert summary[("timing_feed_snapshots", "")] == "2"
    assert summary[("timing_feed_last_change_seen", "")] == "2026-10-01"
    assert summary[("timing_feed_event_dates", "")] == "2024-06-20"
    assert all("traffic-signals-tabular" in row["provenance"] for row in rows)


def test_layout_flags_by_location(covered: Path) -> None:
    rows = read_csv(covered / "layout_flags_by_location.csv")
    assert [
        (
            row["centreline_intersection_id"],
            row["counts"],
            row["counts_during_construction"],
            row["counts_before_current_layout"],
        )
        for row in rows
    ] == [("100", "3", "1", "1"), ("500", "1", "0", "1")]


def test_data_quality_findings(covered: Path) -> None:
    rows = read_csv(covered / "data_quality_findings.csv")
    assert [(row["finding"], row["px"], row["centreline_id"]) for row in rows] == [
        ("signal_no_node_id", "10", ""),
        ("signal_node_id_not_in_intersection_file", "11", "888"),
        ("count_location_id_not_in_intersection_file", "", "999"),
        ("signal_far_from_intersection", "9", "100"),
        ("count_location_far_from_intersection", "", "600"),
    ]
    far = {row["finding"]: float(row["distance_m"]) for row in rows[3:]}
    assert 6000 < far["signal_far_from_intersection"] < 7000
    assert 200 < far["count_location_far_from_intersection"] < 250
    assert [row["in_study_area"] for row in rows] == [
        "true", "true", "true", "false", "true",
    ]  # fmt: skip


def test_coverage_map_is_written(covered: Path) -> None:
    assert (covered / "coverage_map.png").stat().st_size > 10_000


def test_coverage_map_without_study_area_counts(covered: Path) -> None:
    data_dir = covered.parent / "data"
    tables = {
        name: f"read_parquet('{(data_dir / path).as_posix()}')"
        for name, path in TABLES.items()
    }
    tables["turning_volumes_15min"] = (
        f"(SELECT * FROM {tables['turning_volumes_15min']} WHERE false)"
    )
    out = covered.parent / "no_counts_map.png"
    with connect() as con:
        draw_map(con, tables, covered.parent / "study_area.geojson", out)
    assert out.stat().st_size > 10_000


def test_date_range_without_phase_events_is_blank() -> None:
    assert date_range(None, None) is None


def test_screening_sql_fails_if_the_query_path_moves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    query = tmp_path / "screening.sql"
    query.write_text("SELECT px FROM 'elsewhere/signals.parquet';")
    monkeypatch.setattr(coverage_module, "SCREENING_QUERY", query)
    with pytest.raises(BuildError, match="data/marts/signals.parquet"):
        screening_sql("signals")


def test_coverage_without_a_build_fails_clearly(tmp_path: Path) -> None:
    with pytest.raises(BuildError, match="run traffic-sim build"):
        coverage(tmp_path, tmp_path / "coverage")
