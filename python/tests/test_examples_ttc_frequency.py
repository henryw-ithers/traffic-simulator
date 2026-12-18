"""Examples seam tests for TTC frequency (issue #46, spec #40).

Intersection 100 at (-79.37, 43.65), with stops A (about 48 m east), C (about
60 m north) and B (about 153 m east). Three archived timetables:

- T1, dated 2014-05-04 (its calendar's first day). Weekday trips: streetcar
  504 calling at A 08:10 and C 08:12 (one trip, two near stops), 504 at A
  08:40, bus 7 at A 08:20, bus 7 at B 08:30 (too far), bus 7 at A 09:05, the
  subway (Line 1) at A 08:15 and the LRT (Line 5 Eglinton, route type 0, like
  the streetcars) at A 08:25. Saturday: 504 at A 08:05. Sunday: 504 at A 08:50
  and 08:55, and a Saturday night trip at A 32:15 (08:15 on Sunday morning).
- T3, dated 2014-05-25: one weekday bus, at B (too far).
- T2, dated 2020-10-11: one weekday streetcar at A 08:00. One of its
  ``routes.txt`` rows ends in a stray comma.
"""

import json
import zipfile
from pathlib import Path

import duckdb
import pytest

from centreline_fixtures import intersection_row, segment_row, write_centreline
from gtfs_fixtures import write_gtfs, write_timetable
from osm_fixtures import write_extract
from test_build_signals import STUDY_AREA, signal_row, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import tmc_row, write_tmc
from traffic_sim.examples import examples
from traffic_sim.pipeline import build

CENTRE = (-79.37, 43.65)
ENDS = {"101": (-79.38, 43.65), "102": (-79.36, 43.65)}
INTERSECTIONS = [
    intersection_row(cid, f"{cid}1", f"Intersection {cid}", "MJRSL", "", "1", "",
                     lon, lat)
    for cid, (lon, lat) in {"100": CENTRE, **ENDS}.items()
]  # fmt: skip
SEGMENTS = [
    segment_row("1", "Queen St W", "101", "100", "", "", "201200", "Major Arterial",
                [list(ENDS["101"]), list(CENTRE)]),
    segment_row("2", "Queen St W", "100", "102", "", "", "201200", "Major Arterial",
                [list(CENTRE), list(ENDS["102"])]),
]  # fmt: skip
NODES = [(1, -79.38, 43.65001), (2, -79.36, 43.65001)]
WAYS = [(10, [1, 2], {"highway": "primary", "name": "Queen Street West"})]

STOPS = [("A", -79.3694, 43.65), ("C", -79.37, 43.65054), ("B", -79.3681, 43.65)]
ROUTES = [("504", "King", "0"), ("7", "Bathurst", "3"),
          ("1", "Line 1 (Yonge-University)", "1"),
          ("5", "Line 5 Eglinton", "0")]  # fmt: skip
WEEK = [("WK", "1111100"), ("SA", "0000010"), ("SU", "0000001")]
ARCHIVE = Path("ttc-gtfs-archive", "2026-12-14")


def calendar(start: str, end: str) -> list[tuple[str, str, str, str]]:
    return [(service, days, start, end) for service, days in WEEK]


# (count ID, date, clock hours counted)
COUNTS = [
    ("1", "2014-05-13", [8, 9]),  # Tuesday: T1
    ("2", "2014-05-17", [8]),  # Saturday: T1
    ("3", "2014-05-19", [8]),  # Victoria Day, a Monday: T1's Sunday service
    ("4", "2013-05-14", [8]),  # before every timetable
    ("5", "2015-06-02", [8]),  # T3 is over a year old
    ("6", "2014-05-27", [8]),  # T3, newer than T1: none near
    ("7", "2020-10-20", [8]),  # T2
    ("8", "2021-03-02", [8]),  # T2 is under a year old, but 2021 stays blank
    ("9", "2014-05-18", [8]),  # Sunday: T1
]


def count(count_id: str, day: str) -> dict:
    return {"count_id": count_id, "count_date": day, "location_name": "Queen / A",
            "longitude": str(CENTRE[0]), "latitude": str(CENTRE[1]),
            "centreline_type": "2", "centreline_id": "100", "px": "0002"}  # fmt: skip


def hour(c: dict, start: int) -> list[dict]:
    return [
        tmc_row(c, f"{start:02d}:{m:02d}", f"{start + (m + 15) // 60:02d}:"
                f"{(m + 15) % 60:02d}", w_appr_cars_t=10)
        for m in (0, 15, 30, 45)
    ]  # fmt: skip


def trailing_comma(path: Path) -> None:
    """Rewrite ``routes.txt`` with colours, one row ending in a stray comma, as
    in TransitFeeds' 2020-06-23 copy (it defeats DuckDB's CSV sniffer)."""
    with zipfile.ZipFile(path) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    header = files["routes.txt"].decode().split("\r\n")[0]
    rows = [
        f"{short},1,{short},{name},,{kind},,FF00FF,FFFFFF"
        for short, name, kind in ROUTES
    ]
    rows[1] += ","
    files["routes.txt"] = "\r\n".join([header, *rows, ""]).encode()
    with zipfile.ZipFile(path, "w") as archive:
        for name, payload in files.items():
            archive.writestr(name, payload)


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp = tmp_path_factory.mktemp("ttc")
    study_area = tmp / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir, raw_dir = tmp / "data", tmp / "data" / "raw"
    write_signals(raw_dir, [signal_row("0002", *CENTRE, "TransSuite", "SA1",
                                       node_id="100")])  # fmt: skip
    write_centreline(raw_dir, segments=SEGMENTS, intersections=INTERSECTIONS)
    tmc = [
        row for c, day, hours in COUNTS for h in hours for row in hour(count(c, day), h)
    ]
    write_tmc(raw_dir, "tmc_raw_data_2010_2019.csv", "2026-11-21", tmc)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir, NODES, WAYS)
    write_gtfs(raw_dir)  # today's City feed, 2026-11-01: no counts then
    write_timetable(
        raw_dir / ARCHIVE / "gtfs-data-exchange_ttc_20140503_0100.zip",
        calendar("20140504", "20140614"), ROUTES, STOPS,
        [
            ("k1", "504", "WK", [("A", "08:10:00"), ("C", "08:12:00")]),
            ("k2", "504", "WK", [("A", "8:40:00")]),  # no leading zero, as in 2012
            ("b1", "7", "WK", [("A", "08:20:00")]),
            ("b2", "7", "WK", [("B", "08:30:00")]),
            ("b3", "7", "WK", [("A", "09:05:00")]),
            ("s1", "1", "WK", [("A", "08:15:00")]),
            ("l1", "5", "WK", [("A", "08:25:00")]),
            ("k3", "504", "SA", [("A", "08:05:00")]),
            ("n1", "504", "SA", [("A", "32:15:00")]),
            ("k4", "504", "SU", [("A", "08:50:00")]),
            ("k5", "504", "SU", [("A", "08:55:00")]),
        ],
    )  # fmt: skip
    write_timetable(
        raw_dir / ARCHIVE / "gtfs-data-exchange_ttc_20140522_0100.zip",
        calendar("20140525", "20140705"), ROUTES, STOPS,
        [("b4", "7", "WK", [("B", "08:30:00")])],
    )  # fmt: skip
    write_timetable(
        raw_dir / ARCHIVE / "transitfeeds_20201001.zip",
        calendar("20201011", "20201121"), ROUTES, STOPS,
        [("k6", "504", "WK", [("A", "08:00:00")])],
    )  # fmt: skip
    trailing_comma(raw_dir / ARCHIVE / "transitfeeds_20201001.zip")
    history = tmp / "layout_history.yaml"
    history.write_text("[]\n")
    build(raw_dir, data_dir, study_area=study_area, layout_history=history)
    examples(data_dir, tmp / "examples")
    return tmp


@pytest.fixture(scope="module")
def rows(made: Path) -> dict[tuple[int, int], dict]:
    result = duckdb.connect().execute(f"""
        SELECT DISTINCT count_id, hour, ttc_surface_trips, ttc_timetable_date,
            provenance
        FROM '{made / "examples" / "examples.parquet"}'
        """)
    names = [column[0] for column in result.description]
    found = [dict(zip(names, row, strict=True)) for row in result.fetchall()]
    by_hour = {(row["count_id"], row["hour"]): row for row in found}
    assert len(by_hour) == len(found)  # one value per count and hour
    return by_hour


def trips(rows: dict, count_id: int, hour: int = 8) -> int | None:
    return rows[count_id, hour]["ttc_surface_trips"]


def test_counts_bus_and_streetcar_trips_stopping_within_100_m_in_the_hour(
    rows: dict,
) -> None:
    # 504 twice (once though it calls at A and C) and bus 7 at A; not bus 7 at
    # B, the subway or the LRT; bus 7 at 09:05 counts in the 09:00 hour.
    assert trips(rows, 1) == 3
    assert trips(rows, 1, 9) == 1


def test_uses_the_counts_service_day_holidays_running_sunday_service(
    rows: dict,
) -> None:
    assert trips(rows, 2) == 1  # Saturday
    # Sunday: two trips, and Saturday's night trip at 32:15 runs at 08:15.
    assert trips(rows, 9) == 3
    assert trips(rows, 3) == 3  # Victoria Day


def test_uses_the_newest_timetable_on_or_before_the_count(rows: dict) -> None:
    assert rows[1, 8]["ttc_timetable_date"].isoformat() == "2014-05-04"
    # T3 is newer: none of its trips are near, which is 0, not blank.
    assert trips(rows, 6) == 0
    assert rows[6, 8]["ttc_timetable_date"].isoformat() == "2014-05-25"
    assert trips(rows, 7) == 1


def test_blank_before_every_timetable_and_when_the_newest_is_over_a_year_old(
    rows: dict,
) -> None:
    assert trips(rows, 4) is None
    assert rows[4, 8]["ttc_timetable_date"] is None
    assert trips(rows, 5) is None


def test_2021_to_2023_stay_blank(rows: dict) -> None:
    assert trips(rows, 8) is None


def test_provenance_names_the_archive(rows: dict) -> None:
    datasets = {item["dataset"] for item in rows[1, 8]["provenance"]}
    assert {"ttc-gtfs-archive", "ttc-routes-and-schedules"} <= datasets


def test_ttc_trips_record_the_counts_and_intersections_they_are_near(
    made: Path,
) -> None:
    found = duckdb.sql(f"""
        SELECT DISTINCT timetable_date::VARCHAR,
            list_sort([p.dataset FOR p IN provenance])
        FROM '{made / "data" / "marts" / "ttc_trips.parquet"}'
        WHERE timetable_date < DATE '2026-01-01'
        ORDER BY ALL
        """).fetchall()
    # The hourly counts carry the TMC file and the files they were matched with.
    assert [day for day, _ in found] == ["2014-05-04", "2020-10-11"]
    for _, datasets in found:
        assert {
            "ttc-gtfs-archive",
            "traffic-volumes-at-intersections-for-all-modes",
            "intersection-file-city-of-toronto",
        } <= set(datasets)
