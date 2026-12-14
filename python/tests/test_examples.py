"""Examples seam tests (issue #14): build a fixture, run ``examples``, read its output.

Every count has one full hour, 08:00 to 09:00 (12 rows: 4 approaches x 3
movements), so each kept or dropped count is 12 rows.

- Intersection 100: construction 2009 to 2011, layout change on 2021-06-01,
  a TransSuite SA1 signal. Legs: two Major Arterial segments, one Local and a
  trail (not a road, so not a leg). Counts in 2010 (during construction, dropped),
  2019 (before the layout change, dropped), 2022 (also a partial 09:00 hour,
  dropped) and 2023.
- Intersection 300: no layout history, no signal, one Collector leg; a 2018
  count, then counts either side of the pandemic period's edges (2020-03-16,
  2020-03-17, 2022-12-31 and 2023-01-01).
- A 2020 count with retired Centreline ID 999, nowhere near an intersection.
"""

import csv
import json
from datetime import date
from pathlib import Path

import duckdb
import pytest
import yaml

from centreline_fixtures import intersection_row, segment_row, write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_signals import STUDY_AREA, signal_row, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import tmc_row, write_tmc
from traffic_sim.cli import main
from traffic_sim.examples import examples
from traffic_sim.model_config import PANDEMIC_END, PANDEMIC_START
from traffic_sim.pipeline import build

INTERSECTIONS = [
    intersection_row(cid, f"{cid}1", f"Intersection {cid}", "MJRSL", "", "1", "",
                     lon, 43.65)
    for cid, lon in [("100", -79.37), ("300", -79.36)]
]  # fmt: skip


def leg(segment_id: str, other_end: str, code: str, desc: str) -> dict[str, str]:
    return segment_row(segment_id, f"Street {segment_id}", "100", other_end, "", "",
                       code, desc, [[-79.37, 43.65], [-79.38, 43.66]])  # fmt: skip


SEGMENTS = [
    leg("1", "701", "201200", "Major Arterial"),
    leg("2", "702", "201200", "Major Arterial"),
    leg("3", "703", "201500", "Local"),
    leg("4", "704", "204001", "Trail"),
    segment_row("5", "Street 5", "705", "300", "", "", "201400", "Collector",
                [[-79.35, 43.65], [-79.36, 43.65]]),  # fmt: skip
]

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
        "centreline_intersection_ids": [100],
        "start": "2021-06-01",
        "description": "Rebuilt with one fewer lane each way.",
        "sources": [SOURCE],
    },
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
    count("1", "2010-05-04", "100", -79.37),  # during construction
    count("2", "2019-05-07", "100", -79.37),  # before the layout change
    count("3", "2022-05-03", "100", -79.37),  # a Tuesday
    count("4", "2023-05-02", "100", -79.37),
    count("5", "2018-05-01", "300", -79.36),  # no layout history
    count("6", "2020-06-02", "999", -79.33),  # retired ID, unmatched
    count("7", "2020-03-16", "300", -79.36),  # the day before the pandemic period
    count("8", "2020-03-17", "300", -79.36),  # its first day
    count("9", "2022-12-31", "300", -79.36),  # its last day
    count("10", "2023-01-01", "300", -79.36),  # the day after
]


def full_hour(c: dict) -> list[dict]:
    """08:00 to 09:00; north through gets 10 cars a bin plus one truck."""
    bins = [("08:00", "08:15"), ("08:15", "08:30"), ("08:30", "08:45"),
            ("08:45", "09:00")]  # fmt: skip
    rows = [tmc_row(c, start, end, n_appr_cars_t=10) for start, end in bins]
    rows[0]["n_appr_truck_t"] = "1"
    return rows


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build into ``<tmp>/data`` and run examples into ``<tmp>/examples``."""
    tmp_path = tmp_path_factory.mktemp("examples")
    study_area = tmp_path / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    write_signals(
        raw_dir, [signal_row("0002", -79.37, 43.65, "TransSuite", "SA1", node_id="100")]
    )
    write_centreline(raw_dir, segments=SEGMENTS, intersections=INTERSECTIONS)
    rows = [row for c in COUNTS for row in full_hour(c)]
    rows.append(tmc_row(COUNTS[2], "09:00", "09:15", n_appr_cars_t=5))  # partial
    write_tmc(raw_dir, "tmc_raw_data_2010_2019.csv", "2026-11-21", rows)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir, [("1", "Union Station - Subway Platform", -79.38, 43.645)])
    history = tmp_path / "layout_history.yaml"
    history.write_text(yaml.safe_dump(EVENTS))
    build(raw_dir, data_dir, study_area=study_area, layout_history=history)
    examples(data_dir, tmp_path / "examples")
    return tmp_path / "examples"


def read_examples(made: Path) -> list[dict]:
    result = duckdb.connect().execute(f"""
        SELECT * EXCLUDE (provenance) FROM '{made / "examples.parquet"}'
        ORDER BY count_id, approach, movement
        """)
    names = [column[0] for column in result.description]
    return [dict(zip(names, row, strict=True)) for row in result.fetchall()]


def test_filters_keep_only_usable_full_hours(made: Path) -> None:
    rows = read_examples(made)
    assert sorted({row["count_id"] for row in rows}) == [3, 4, 5, 7, 8, 9, 10]
    assert len(rows) == 84
    assert {row["hour"] for row in rows} == {8}


def test_rows_dropped_per_filter_are_saved(made: Path) -> None:
    with (made / "examples_dropped.csv").open(newline="", encoding="utf-8") as f:
        dropped = {row["filter"]: int(row["rows_dropped"]) for row in csv.DictReader(f)}
    assert dropped == {
        "unmatched_intersection": 12,
        "partial_hour": 12,
        "during_construction": 12,
        "before_current_layout": 12,
    }


def row_for(rows: list[dict], count_id: int, approach: str, movement: str) -> dict:
    [row] = [
        r for r in rows
        if (r["count_id"], r["approach"], r["movement"])
        == (count_id, approach, movement)
    ]  # fmt: skip
    return row


def test_features_of_a_signalized_intersection_with_history(made: Path) -> None:
    row = row_for(read_examples(made), 3, "N", "through")
    assert row["volume"] == 41  # 4 bins x 10 cars + 1 truck
    assert (row["hour"], row["day_of_week"], row["month"], row["year"]) == (
        8, 2, 5, 2022,  # 2022-05-03 is a Tuesday (ISO day 2)
    )  # fmt: skip
    assert row["highest_road_class"] == "Major Arterial"
    assert row["lowest_road_class"] == "Local"
    assert row["leg_count"] == 3  # the trail isn't a road
    assert row["road_class_group"] == "arterial"
    assert row["is_peak"] is True  # Tuesday 08:00
    assert (row["signal_system"], row["control_mode"]) == ("TransSuite", "SA1")
    assert row["is_signalized"] is True
    assert (round(row["longitude"], 2), round(row["latitude"], 2)) == (-79.37, 43.65)
    assert row["layout_history_known"] is True
    assert row["in_study_area"] is True
    assert str(row["count_date"]) == "2022-05-03"
    assert row["centreline_intersection_id"] == 100


def test_years_since_last_count_uses_only_earlier_counts(made: Path) -> None:
    rows = read_examples(made)
    # The 2019 count was dropped as an example but still was a count there:
    # 2019-05-07 to 2022-05-03 is 1092 days.
    assert round(row_for(rows, 3, "N", "through")["years_since_last_count"], 4) == (
        round(1092 / 365.25, 4)
    )
    # 2022-05-03 to 2023-05-02 is 364 days; the later count doesn't count for 3.
    assert round(row_for(rows, 4, "E", "left")["years_since_last_count"], 4) == (
        round(364 / 365.25, 4)
    )


def test_features_of_an_unsignalized_intersection_without_history(made: Path) -> None:
    row = row_for(read_examples(made), 5, "N", "through")
    assert row["years_since_last_count"] is None
    assert row["layout_history_known"] is False
    assert (row["signal_system"], row["control_mode"]) == (None, None)
    assert row["is_signalized"] is False
    assert (row["highest_road_class"], row["lowest_road_class"]) == (
        "Collector", "Collector",
    )  # fmt: skip
    assert row["leg_count"] == 1
    assert row["road_class_group"] == "collector"


def test_pandemic_period_runs_from_the_emergency_to_the_model_configs_end(
    made: Path,
) -> None:
    rows = read_examples(made)
    assert {
        c: row_for(rows, c, "N", "through")["pandemic_period"]
        for c in (3, 4, 5, 7, 8, 9, 10)
    } == {3: True, 4: False, 5: False, 7: False, 8: True, 9: True, 10: False}
    assert PANDEMIC_START == date(2020, 3, 17)
    assert PANDEMIC_END == date(2022, 12, 31)


def test_provenance_names_every_source(made: Path) -> None:
    [(datasets,)] = duckdb.connect().execute(f"""
        SELECT list_sort(list_distinct([p.dataset FOR p IN provenance]))
        FROM '{made / "examples.parquet"}' WHERE count_id = 3 LIMIT 1
        """).fetchall()
    expected = {
        "toronto-centreline-tcl",
        "traffic-signals-tabular",
        "ttc-routes-and-schedules",
    }
    assert expected <= set(datasets)
    with (made / "examples_dropped.csv").open(newline="", encoding="utf-8") as f:
        assert all(
            "toronto-centreline-tcl" in r["provenance"] for r in csv.DictReader(f)
        )


def test_command_prints_rows_dropped_and_examples(
    made: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = made.parent / "data"
    assert main(["examples", "--data-dir", str(data_dir), "--out-dir", str(made)]) == 0
    printed = capsys.readouterr().out
    assert "partial_hour: 12" in printed
    assert "examples: 84" in printed


# Calendar (issue #35): one count a day at intersection 300, each on a date
# whose holiday or school status is worked out by hand.
CALENDAR_DAYS = {
    "2007-02-19": (False, None),  # third Monday of Feb, before Family Day began
    "2008-02-18": (True, None),  # the first Family Day; no school year on file
    "2018-05-21": (True, None),  # Victoria Day (Monday before May 25)
    "2018-09-04": (False, True),  # first day of the fixture school year
    "2018-09-08": (False, False),  # a Saturday
    "2018-10-08": (True, False),  # Thanksgiving (second Monday of October)
    "2019-01-07": (False, True),  # first Monday after winter break
    "2019-03-12": (False, False),  # March break
    "2019-04-19": (True, False),  # Good Friday (Easter 2019 was April 21)
    "2019-04-22": (False, False),  # Easter Monday: schools shut, not statutory
    "2019-05-07": (False, True),
    "2019-06-28": (False, False),  # after the last day
    "2019-08-05": (False, False),  # Civic Holiday: not statutory; summer
    # New Year's Day fell on a Saturday: observed Monday, but schools reopened.
    "2011-01-03": (True, True),
    "2021-12-27": (True, None),  # Christmas fell on a Saturday: observed Monday
    "2021-12-28": (True, None),  # Boxing Day fell on a Sunday: observed Tuesday
    # COVID-19 closures to in-person classes (reference/school_closures.csv).
    "2021-01-05": (False, False),  # remote learning after the winter break
    "2021-02-16": (False, True),  # Toronto schools back in person
    "2021-04-07": (False, False),  # Toronto Public Health's Section 22 order
}

SCHOOL_CALENDAR = [
    "school_year,first_day,last_day,winter_break_start,winter_break_end,"
    "march_break_start,march_break_end,source",
    "2018-2019,2018-09-04,2019-06-27,2018-12-24,2019-01-04,2019-03-11,2019-03-15,"
    "https://www.tdsb.on.ca/example",
    "2010-2011,2010-09-07,2011-06-29,2010-12-20,2010-12-31,2011-03-14,2011-03-18,"
    "https://www.tdsb.on.ca/example",
    "2020-2021,2020-09-15,2021-06-29,2020-12-21,2021-01-01,2021-04-12,2021-04-16,"
    "https://www.tdsb.on.ca/example",
]


@pytest.fixture(scope="module")
def calendar_rows(tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict]:
    """Examples for ``CALENDAR_DAYS``, keyed by count date (north through)."""
    tmp_path = tmp_path_factory.mktemp("calendar")
    study_area = tmp_path / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    write_signals(raw_dir, [signal_row("0002", -79.37, 43.65, "TransSuite", "SA1")])
    write_centreline(raw_dir, segments=SEGMENTS, intersections=INTERSECTIONS)
    counts = [count(str(i), day, "300", -79.36) for i, day in enumerate(CALENDAR_DAYS)]
    write_tmc(raw_dir, "tmc_raw_data_2010_2019.csv", "2026-11-21",
              [row for c in counts for row in full_hour(c)])  # fmt: skip
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir, [("1", "Union Station - Subway Platform", -79.38, 43.645)])
    history = tmp_path / "layout_history.yaml"
    history.write_text("[]")
    build(raw_dir, data_dir, study_area=study_area, layout_history=history)
    calendar = tmp_path / "school_calendar.csv"
    calendar.write_text("\n".join(SCHOOL_CALENDAR) + "\n")
    examples(data_dir, tmp_path / "examples", school_calendar=calendar)
    rows = read_examples(tmp_path / "examples")
    return {
        str(r["count_date"]): r
        for r in rows
        if (r["approach"], r["movement"]) == ("N", "through")
    }


def test_is_holiday_follows_ontario_statutory_holidays(
    calendar_rows: dict[str, dict],
) -> None:
    assert {day: r["is_holiday"] for day, r in calendar_rows.items()} == {
        day: holiday for day, (holiday, _) in CALENDAR_DAYS.items()
    }


def test_is_school_day_from_the_school_calendar_file(
    calendar_rows: dict[str, dict],
) -> None:
    assert {day: r["is_school_day"] for day, r in calendar_rows.items()} == {
        day: school for day, (_, school) in CALENDAR_DAYS.items()
    }
