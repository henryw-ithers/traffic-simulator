"""Examples seam tests for the lane features (issue #31, group 1 on #25).

A four-way intersection, 100 at (-79.37, 43.65):

- Queen St W (Major Arterial) runs west to 101 and east to 102. One OSM way
  runs along it eastwards, with 3 lanes forward (eastbound) and 2 backward.
- Side St (Local) runs north to 103 and south to 104. An OSM way runs north
  from 100 with 4 lanes; the south leg has no OSM road.

Counts on Tuesday 2023-05-02 (08:00 and 11:00), Saturday 2023-05-06 (08:00) and
Victoria Day, Monday 2023-05-22 (08:00).
"""

import json

import duckdb
import pytest

from centreline_fixtures import intersection_row, segment_row, write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_signals import STUDY_AREA, signal_row, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import tmc_row, write_tmc
from traffic_sim import examples as examples_module
from traffic_sim.examples import examples
from traffic_sim.pipeline import build

CENTRE = (-79.37, 43.65)
ENDS = {"101": (-79.38, 43.65), "102": (-79.36, 43.65), "103": (-79.37, 43.66),
        "104": (-79.37, 43.64)}  # fmt: skip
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

# OSM ways sit about 1 m off the Centreline.
NODES = [(1, -79.38, 43.65001), (2, -79.36, 43.65001), (3, -79.37001, 43.65),
         (4, -79.37001, 43.66)]  # fmt: skip
WAYS = [
    (10, [1, 2], {"highway": "primary", "name": "Queen Street West", "lanes": "5",
                  "lanes:forward": "3", "lanes:backward": "2",
                  "turn:lanes:forward": "left|through|through;right"}),
    (11, [3, 4], {"highway": "residential", "name": "Side Street", "lanes": "4",
                  "parking:left": "lane", "parking:right": "no",
                  "parking:left:restriction:conditional":
                      "no_stopping @ (Mo-Fr 07:00-09:00)"}),
]  # fmt: skip

# Queen St W's south side, 101 to 100: no stopping 07:00 to 10:00 on weekdays.
RUSH_HOUR = (
    "street,side,from_intersection_id,to_intersection_id,no_stopping,source\n"
    "Queen St W,South,101,100,07:00-10:00,Chapter 950 Schedule XIV (fixture)\n"
)


def count(count_id: str, day: str) -> dict:
    return {"count_id": count_id, "count_date": day, "location_name": "Queen / Side",
            "longitude": str(CENTRE[0]), "latitude": str(CENTRE[1]),
            "centreline_type": "2", "centreline_id": "100", "px": "0002"}  # fmt: skip


def hour(c: dict, start: int) -> list[dict]:
    return [
        tmc_row(c, f"{start:02d}:{m:02d}", f"{start + (m + 15) // 60:02d}:"
                f"{(m + 15) % 60:02d}", w_appr_cars_t=10)
        for m in (0, 15, 30, 45)
    ]  # fmt: skip


@pytest.fixture(scope="module")
def rows(tmp_path_factory: pytest.TempPathFactory) -> list[dict]:
    tmp = tmp_path_factory.mktemp("lanes")
    study_area = tmp / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir, raw_dir = tmp / "data", tmp / "data" / "raw"
    write_signals(raw_dir, [signal_row("0002", *CENTRE, "TransSuite", "SA1",
                                       node_id="100")])  # fmt: skip
    write_centreline(raw_dir, segments=SEGMENTS, intersections=INTERSECTIONS)
    tuesday, saturday = count("1", "2023-05-02"), count("2", "2023-05-06")
    victoria_day = count("3", "2023-05-22")
    write_tmc(raw_dir, "tmc_raw_data_2020_2029.csv", "2026-11-21",
              hour(tuesday, 8) + hour(tuesday, 11) + hour(saturday, 8)
              + hour(victoria_day, 8))  # fmt: skip
    write_timing_fixture(raw_dir)
    write_extract(raw_dir, NODES, WAYS)
    write_gtfs(raw_dir, [("1", "Union Station - Subway Platform", -79.38, 43.645)])
    history = tmp / "layout_history.yaml"
    history.write_text("[]\n")
    build(raw_dir, data_dir, study_area=study_area, layout_history=history)
    rush_hour = tmp / "rush_hour.csv"
    rush_hour.write_text(RUSH_HOUR)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(examples_module, "RUSH_HOUR_FILE", rush_hour)
        examples(data_dir, tmp / "examples")
    result = duckdb.connect().execute(f"""
        SELECT * EXCLUDE (provenance) FROM '{tmp / "examples" / "examples.parquet"}'
        WHERE movement = 'through'
        """)
    names = [column[0] for column in result.description]
    return [dict(zip(names, row, strict=True)) for row in result.fetchall()]


def at(rows: list[dict], count_id: int, hour: int, approach: str) -> dict:
    [row] = [
        r for r in rows
        if (r["count_id"], r["hour"], r["approach"]) == (count_id, hour, approach)
    ]  # fmt: skip
    return row


def test_effective_lanes_differ_between_8_am_and_11_am_on_a_rush_hour_route(
    rows: list[dict],
) -> None:
    # Eastbound (the W approach) keeps to the south curb: no stopping 07:00 to
    # 10:00, so all 3 lanes at 08:00 and parking takes one at 11:00.
    assert at(rows, 1, 8, "W")["effective_lanes"] == 3
    assert at(rows, 1, 11, "W")["effective_lanes"] == 2
    assert at(rows, 1, 8, "W")["parking_source"] == "bylaw"
    # The rule is weekdays except public holidays: Saturday and Victoria Day
    # at 08:00 have parking.
    assert at(rows, 2, 8, "W")["effective_lanes"] == 2
    assert at(rows, 3, 8, "W")["effective_lanes"] == 2


def test_osm_parking_tags_on_the_curb_side_come_first(rows: list[dict]) -> None:
    # Side St's way runs north from 100, so southbound traffic (the N approach)
    # travels against it, along its left: parking there, no stopping 07:00 to
    # 09:00 on weekdays. 4 lanes two-way is 2 towards the intersection.
    north_8, north_11 = at(rows, 1, 8, "N"), at(rows, 1, 11, "N")
    assert north_8["approach_lanes"] == 2
    assert (north_8["effective_lanes"], north_11["effective_lanes"]) == (2, 1)
    assert north_8["parking_source"] == "osm"


def test_road_class_defaults_fill_what_osm_and_the_by_law_leave_blank(
    rows: list[dict],
) -> None:
    # Westbound Queen (E approach): 2 lanes backward from OSM; the by-law rule
    # is for the south side only, so the Major Arterial default: no parking.
    east = at(rows, 1, 11, "E")
    assert (east["approach_lanes"], east["effective_lanes"]) == (2, 2)
    assert (east["lanes_source"], east["parking_source"]) == ("osm", "default")
    # Side St south has no OSM road: Local, 1 lane, parking (kept at 1 lane).
    south = at(rows, 1, 11, "S")
    assert south["approach_lanes"] is None
    assert south["effective_lanes"] == 1
    assert (south["lanes_source"], south["parking_source"]) == ("default", "default")


def test_turn_lanes_come_from_the_approach_direction(rows: list[dict]) -> None:
    west, east = at(rows, 1, 8, "W"), at(rows, 1, 8, "E")
    # left|through|through;right, forward (eastbound)
    turns = ("left_turn_lanes", "through_lanes", "right_turn_lanes")
    assert [west[c] for c in turns] == [1, 2, 1]
    assert east["through_lanes"] is None  # no turn:lanes:backward
