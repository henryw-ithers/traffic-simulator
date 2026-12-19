"""Examples seam tests for businesses (issue #43, a group of spec #40).

Intersection 100 at (-79.37, 43.65) and intersection 300 at (-79.33, 43.65),
3.2 km apart. Hand-made January 1 snapshots for 2014, 2016 and 2017 (none for
2015), with features around 100 (distances from 100, at about 111,105 m per
degree of latitude and 80,667 m per degree of longitude there):

- 2014: a bakery node 100 m north and an office node 480 m east (businesses);
  a bench 50 m north, a parking node 30 m south and a
  ``waste_basket;recycling`` bin 60 m south (street furniture and parking,
  not businesses); a cafe node 520 m east (just outside 500 m).
  Two businesses.
- 2016: as 2014, plus a supermarket mapped as a closed way (a 40 m square
  centred 200 m south), a parking lot mapped as a closed way, and a vacant
  shop node. Three businesses.
- 2017: as 2016, plus a restaurant node 300 m west. Four businesses.

Counts at 100 on 2013-05-07 (before the first snapshot), 2014-05-06,
2015-05-05 (no 2015 snapshot: the 2014 one), 2016-05-03 and 2017-05-02, and
at 300 on 2016-05-03 (no business within 500 m).
"""

import json
from pathlib import Path

import duckdb
import pytest

from centreline_fixtures import intersection_row, segment_row, write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract, write_snapshot
from test_build_signals import STUDY_AREA, signal_row, write_signals
from test_examples import count
from timing_fixtures import write_timing_fixture
from tmc_fixtures import tmc_row, write_tmc
from traffic_sim.examples import examples
from traffic_sim.pipeline import build

LAT_M = 1 / 111_105  # degrees of latitude per metre at 43.65 N
LON_M = 1 / 80_667  # degrees of longitude per metre at 43.65 N
X, Y = -79.37, 43.65  # intersection 100

INTERSECTIONS = [
    intersection_row(cid, f"{cid}1", f"Intersection {cid}", "MJRSL", "", "1", "",
                     lon, 43.65)
    for cid, lon in [("100", X), ("300", -79.33)]
]  # fmt: skip
SEGMENTS = [
    segment_row("1", "Street 1", "100", "300", "", "", "201200", "Major Arterial",
                [[X, Y], [-79.33, 43.65]]),  # fmt: skip
]
ROAD_NODES = [(1, X, Y), (3, -79.33, Y)]
ROAD = [(10, [1, 3], {"highway": "primary"})]


def square(way_id: int, first_node: int, north_m: float, tags: dict) -> tuple:
    """A closed way: a 40 m square centred ``north_m`` north of 100."""
    corners = [(-20, -20), (20, -20), (20, 20), (-20, 20)]
    nodes = [
        (first_node + k, X + dx * LON_M, Y + (north_m + dy) * LAT_M)
        for k, (dx, dy) in enumerate(corners)
    ]
    refs = [n[0] for n in nodes]
    return nodes, (way_id, [*refs, refs[0]], tags)


NODES_2014 = [
    (501, X, Y + 100 * LAT_M, {"shop": "bakery"}),
    (502, X, Y + 50 * LAT_M, {"amenity": "bench"}),
    (503, X + 480 * LON_M, Y, {"office": "company"}),
    (504, X + 520 * LON_M, Y, {"amenity": "cafe"}),
    (505, X, Y - 30 * LAT_M, {"amenity": "parking"}),
    (508, X, Y - 60 * LAT_M, {"amenity": "waste_basket;recycling"}),
]
SUPERMARKET_NODES, SUPERMARKET = square(601, 610, -200, {"shop": "supermarket"})
LOT_NODES, LOT = square(602, 620, 150, {"amenity": "parking"})
NODES_2016 = [
    *NODES_2014,
    *SUPERMARKET_NODES,
    *LOT_NODES,
    (506, X - 100 * LON_M, Y, {"shop": "vacant"}),
]
NODES_2017 = [*NODES_2016, (507, X - 300 * LON_M, Y, {"amenity": "restaurant"})]

COUNTS = [
    count("1", "2013-05-07", "100", X),
    count("2", "2014-05-06", "100", X),
    count("3", "2015-05-05", "100", X),
    count("4", "2016-05-03", "100", X),
    count("5", "2017-05-02", "100", X),
    count("6", "2016-05-03", "300", -79.33),
]


def hour(c: dict, start: int) -> list[dict]:
    return [
        tmc_row(
            c, f"{start:02}:{m:02}", f"{start + (m + 15) // 60:02}:{(m + 15) % 60:02}"
        )
        for m in (0, 15, 30, 45)
    ]


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp_path = tmp_path_factory.mktemp("businesses")
    study_area = tmp_path / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    write_signals(raw_dir, [signal_row("0002", X, Y, "TransSuite", "SA1")])
    write_centreline(raw_dir, segments=SEGMENTS, intersections=INTERSECTIONS)
    tmc = [row for c in COUNTS for row in hour(c, 8)]
    write_tmc(raw_dir, "tmc_raw_data_2010_2019.csv", "2026-11-21", tmc)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir, ROAD_NODES + NODES_2017, ROAD + [SUPERMARKET, LOT])
    write_snapshot(raw_dir, 2014, ROAD_NODES + NODES_2014, ROAD)
    for year, nodes in [(2016, NODES_2016), (2017, NODES_2017)]:
        write_snapshot(raw_dir, year, ROAD_NODES + nodes, ROAD + [SUPERMARKET, LOT])
    write_gtfs(raw_dir)
    build(raw_dir, data_dir, study_area=study_area)
    examples(data_dir, tmp_path / "examples")
    return tmp_path


@pytest.fixture(scope="module")
def rows(made: Path) -> dict:
    result = duckdb.connect().execute(f"""
        SELECT DISTINCT count_id, businesses_500m, businesses_snapshot_date
        FROM '{made / "examples" / "examples.parquet"}'
        """)
    found = {row[0]: row[1:] for row in result.fetchall()}
    return {
        count_id: (number, snapshot and str(snapshot))
        for count_id, (number, snapshot) in found.items()
    }


def test_businesses_are_counted_within_500_m(rows: dict) -> None:
    # The bakery and the office; not the bench, the parking, the bin or the
    # cafe 520 m away.
    assert rows[2] == (2, "2014-01-01")


def test_a_count_before_the_first_snapshot_is_blank(rows: dict) -> None:
    assert rows[1] == (None, None)


def test_a_count_uses_the_latest_snapshot_on_or_before_its_date(rows: dict) -> None:
    # No 2015 snapshot: the 2014 one, never the 2016 one.
    assert rows[3] == (2, "2014-01-01")
    # The 2016 snapshot adds the supermarket (a closed way, at its centre) but
    # not the parking lot or the vacant shop; the 2017 restaurant isn't seen.
    assert rows[4] == (3, "2016-01-01")
    assert rows[5] == (4, "2017-01-01")


def test_no_business_within_500_m_is_zero_not_blank(rows: dict) -> None:
    assert rows[6] == (0, "2016-01-01")


def test_staged_businesses_record_the_snapshot_and_the_clip_boxs_source(
    made: Path,
) -> None:
    found = duckdb.sql(f"""
        SELECT DISTINCT list_sort([p.dataset FOR p IN provenance])
        FROM '{made / "data" / "staged" / "osm_businesses.parquet"}'
        """).fetchall()
    assert found == [
        (["geofabrik-ontario-snapshots", "intersection-file-city-of-toronto"],)
    ]
