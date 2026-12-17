"""Examples seam tests for the population group (issue #45, group of #40).

One intersection, 100 at (-79.37, 43.65), where Queen St W (east-west) meets
Side St (north-south). Its 2016 dissemination blocks (about 80 m per 0.001
degrees of longitude and 111 m per 0.001 of latitude)::

        +------+------+
        |  A   |  B   |      A: 100 people, 0.05 km²; B: 50, 0.03 km²
        +------X------+      C meets X only at its corner: 20, 0.02 km²
         E      |  C  |  D   E: 20 m off both streets: doesn't touch
                +-----+      D: 300 m east: doesn't touch

So 2016 touches A, B and C: 170 people over 0.10 km², 1,700 per km². In 2011
one big block holds the intersection: 300 people over 0.5 km² (600 per km²).
In 2021 A holds 200: 270 people, 2,700 per km².

Census days: 10 May 2011, 10 May 2016, 11 May 2021.
"""

import json
from pathlib import Path

import duckdb
import pytest

from census_fixtures import write_census
from centreline_fixtures import intersection_row, segment_row, write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_signals import STUDY_AREA, signal_row, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import tmc_row, write_tmc
from traffic_sim.examples import examples
from traffic_sim.pipeline import build
from traffic_sim.raw import BuildError

X, Y = -79.37, 43.65
CENTRE = (X, Y)
ENDS = {"101": (X - 0.01, Y), "102": (X + 0.01, Y), "103": (X, Y + 0.01),
        "104": (X, Y - 0.01)}  # fmt: skip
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
    segment_row("3", "Side St", "100", "103", "", "", "201500", "Local",
                [list(CENTRE), list(ENDS["103"])]),
    segment_row("4", "Side St", "104", "100", "", "", "201500", "Local",
                [list(ENDS["104"]), list(CENTRE)]),
]  # fmt: skip


def box(x0: float, y0: float, x1: float, y1: float) -> list[tuple[float, float]]:
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


A = ("35200001001", 100, 0.05, box(X - 0.002, Y, X, Y + 0.002))
B = ("35200001002", 50, 0.03, box(X, Y, X + 0.002, Y + 0.002))
C = ("35200001003", 20, 0.02, box(X, Y - 0.002, X + 0.002, Y))
D = ("35200001004", 1000, 0.04, box(X + 0.0035, Y - 0.002, X + 0.0055, Y))
E = ("35200001005", 7, 0.01, box(X - 0.002, Y - 0.002, X - 0.00025, Y - 0.00018))
BLOCKS = {
    2011: [("35200000001", 300, 0.5, box(X - 0.01, Y - 0.01, X + 0.01, Y + 0.01))],
    2016: [A, B, C, D, E],
    2021: [("35200001001", 200, 0.05, A[3]), B, C, D, E],
}

COUNTS = {  # count id: date
    "1": "2011-05-09",  # the day before the 2011 census: blank
    "2": "2011-05-10",  # census day: 2011
    "3": "2016-05-09",  # still 2011
    "4": "2016-05-10",  # 2016
    "5": "2021-05-10",  # still 2016
    "6": "2023-05-02",  # 2021
}


def count(count_id: str, day: str) -> dict:
    return {"count_id": count_id, "count_date": day, "location_name": "Queen / Side",
            "longitude": str(X), "latitude": str(Y), "centreline_type": "2",
            "centreline_id": "100", "px": "0002"}  # fmt: skip


def hour(c: dict) -> list[dict]:
    bins = [("08:00", "08:15"), ("08:15", "08:30"), ("08:30", "08:45"),
            ("08:45", "09:00")]  # fmt: skip
    return [tmc_row(c, start, end, w_appr_cars_t=10) for start, end in bins]


def make_world(tmp: Path, census_years: list[int]) -> Path:
    study_area = tmp / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir, raw_dir = tmp / "data", tmp / "data" / "raw"
    write_signals(raw_dir, [signal_row("0002", X, Y, "TransSuite", "SA1",
                                       node_id="100")])  # fmt: skip
    write_centreline(raw_dir, segments=SEGMENTS, intersections=INTERSECTIONS)
    for decade, ids in (("2010_2019", "1234"), ("2020_2029", "56")):
        rows = [row for i in ids for row in hour(count(i, COUNTS[i]))]
        write_tmc(raw_dir, f"tmc_raw_data_{decade}.csv", "2026-11-21", rows)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir, [("1", "Union Station - Subway Platform", -79.38, 43.645)])
    for year in census_years:
        write_census(raw_dir, year, BLOCKS[year])
    build(raw_dir, data_dir, study_area=study_area)
    return data_dir


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp = tmp_path_factory.mktemp("population")
    data_dir = make_world(tmp, [2011, 2016, 2021])
    examples(data_dir, tmp / "examples")
    return tmp / "examples" / "examples.parquet"


def population(made: Path, count_id: int) -> tuple:
    [row] = duckdb.connect().execute(f"""
        SELECT DISTINCT census_block_population, census_block_density,
            census_year
        FROM '{made}' WHERE count_id = {count_id}
        """).fetchall()
    return row


def test_touching_blocks_include_one_meeting_only_at_a_corner(made: Path) -> None:
    # A, B and C (corner only); not D (300 m away) nor E (20 m away).
    assert population(made, 4)[0] == 170


def test_density_is_population_over_combined_area(made: Path) -> None:
    assert population(made, 4)[1] == pytest.approx(170 / 0.10)
    assert population(made, 6)[1] == pytest.approx(270 / 0.10)


def test_each_count_uses_the_latest_census_by_census_day(made: Path) -> None:
    assert population(made, 2) == (300, pytest.approx(600), 2011)
    assert population(made, 3) == (300, pytest.approx(600), 2011)
    assert population(made, 4)[2] == 2016
    assert population(made, 5)[0] == 170
    assert population(made, 6)[0] == 270


def test_counts_before_the_2011_census_are_blank(made: Path) -> None:
    assert population(made, 1) == (None, None, None)


def test_the_population_table_records_its_sources(made: Path) -> None:
    [(provenance,)] = duckdb.connect().execute(f"""
        SELECT DISTINCT provenance FROM '{made}' WHERE count_id = 4
        """).fetchall()
    assert {"dataset": "statcan-census", "download_date": "2026-12-14"} in [
        {"dataset": p["dataset"], "download_date": str(p["download_date"])}
        for p in provenance
    ]


def test_without_census_files_the_columns_are_blank(tmp_path: Path) -> None:
    data_dir = make_world(tmp_path, [])
    examples(data_dir, tmp_path / "examples")
    made = tmp_path / "examples" / "examples.parquet"
    assert population(made, 6) == (None, None, None)


def test_some_censuses_without_the_others_is_an_error(tmp_path: Path) -> None:
    # A missing 2016 would let 2017 counts use 2011 silently.
    with pytest.raises(BuildError, match="2016"):
        make_world(tmp_path, [2011, 2021])
