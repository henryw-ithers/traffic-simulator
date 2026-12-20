"""Examples seam tests for the midblock features (issue #56).

Intersection 100 at (-79.37, 43.65). Queen St W runs west from it through 101
(about 400 m) to 105 (about 1.2 km) and 106 (about 1.6 km), and east to 102;
Side St runs north to 103 and south to 104. TMCs at 100 only, 08:00 to 09:00.
"""

import json
from itertools import pairwise
from pathlib import Path

import duckdb
import pytest

from centreline_fixtures import intersection_row, segment_row, write_centreline
from gtfs_fixtures import write_gtfs
from midblock_fixtures import midblock_bins, write_midblock
from osm_fixtures import write_extract
from test_build_signals import STUDY_AREA, signal_row, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import tmc_row, write_tmc
from traffic_sim.examples import examples
from traffic_sim.pipeline import build

CENTRE = (-79.37, 43.65)
NODES = {"100": CENTRE, "101": (-79.375, 43.65), "105": (-79.385, 43.65),
         "106": (-79.39, 43.65), "102": (-79.36, 43.65), "103": (-79.37, 43.655),
         "104": (-79.37, 43.645)}  # fmt: skip
INTERSECTIONS = [
    intersection_row(cid, f"{cid}1", f"Intersection {cid}", "MJRSL", "", "1", "",
                     lon, lat)
    for cid, (lon, lat) in NODES.items()
]  # fmt: skip


def segment(cid: str, street: str, a: str, b: str) -> dict:
    return segment_row(cid, street, a, b, "", "", "201200", "Major Arterial",
                       [list(NODES[a]), list(NODES[b])])  # fmt: skip


SEGMENTS = [
    segment("1", "Queen St W", "101", "100"),  # digitized towards 100
    segment("2", "Queen St W", "100", "102"),
    segment("3", "Side St", "100", "103"),
    segment("4", "Side St", "104", "100"),
    segment("5", "Queen St W", "101", "105"),  # digitized away from 100
    segment("6", "Queen St W", "105", "106"),  # starts 1.2 km from 100
]


def count(count_id: int, day: str) -> dict:
    return {"count_id": str(count_id), "count_date": day,
            "location_name": "Queen / Side", "longitude": str(CENTRE[0]),
            "latitude": str(CENTRE[1]), "centreline_type": "2",
            "centreline_id": "100", "px": "0002"}  # fmt: skip


def rows_of(
    tmp: Path, days: dict[int, str], midblock: dict[str, list[dict]] | None
) -> dict:
    """Examples' midblock columns by (count ID, approach, movement)."""
    tmp.mkdir(exist_ok=True)
    study_area = tmp / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data, raw = tmp / "data", tmp / "data" / "raw"
    write_signals(raw, [signal_row("0002", *CENTRE, "TransSuite", "SA1",
                                   node_id="100")])  # fmt: skip
    write_centreline(raw, segments=SEGMENTS, intersections=INTERSECTIONS)
    write_tmc(raw, "tmc_raw_data_2000_2029.csv", "2026-11-21", [
        tmc_row(count(cid, day), start, end, w_appr_cars_t=10)
        for cid, day in days.items()
        for start, end in pairwise(["08:00", "08:15", "08:30", "08:45", "09:00"])
    ])  # fmt: skip
    write_timing_fixture(raw)
    write_extract(raw)
    write_gtfs(raw)
    if midblock is not None:
        write_midblock(raw, midblock)
    build(raw, data, study_area=study_area)
    examples(data, data / "marts")
    found = duckdb.sql(f"""
        SELECT count_id, approach, movement, midblock_approach_volume,
            midblock_approach_km, midblock_approach_years,
            midblock_approach_count_date, midblock_exit_volume, midblock_exit_km,
            midblock_exit_count_date, provenance
        FROM '{data / "marts" / "examples.parquet"}'""").df()
    return {(r.count_id, r.approach, r.movement): r for r in found.itertuples()}


THU, SAT = "2010-06-03", "2010-06-05"


def test_approach_and_exit_streets_by_direction(tmp_path: Path) -> None:
    rows = rows_of(tmp_path, {1: THU}, {"volume": [
        # West block, touching: eastbound heads towards 100, westbound away.
        *midblock_bins(10, "1", "2009-06-02", 8, "EB", 20),
        *midblock_bins(10, "1", "2009-06-02", 8, "WB", 5),
        *midblock_bins(11, "2", "2009-06-02", 8, "EB", 15),
    ]})  # fmt: skip
    through = rows[1, "W", "through"]
    assert through.midblock_approach_volume == 80  # an hour of four bins
    assert through.midblock_approach_km == 0
    assert through.midblock_approach_years == pytest.approx(366 / 365.25)
    assert through.midblock_exit_volume == 60  # eastbound on the east block
    # From the north, turning right heads west: westbound on the west block.
    assert rows[1, "N", "right"].midblock_exit_volume == 20
    # The east block's count saw nobody westbound: unknown, not zero.
    assert str(rows[1, "E", "through"].midblock_approach_volume) == "nan"
    datasets = {s["dataset"] for s in through.provenance}
    assert (
        "traffic-volumes-midblock-vehicle-speed-volume-and-classification-counts"
        in (datasets)
    )


def test_the_nearest_block_wins_within_a_kilometre(tmp_path: Path) -> None:
    far = midblock_bins(20, "5", "2009-06-02", 8, "EB", 30)
    beyond = midblock_bins(21, "6", "2009-06-02", 8, "EB", 99)
    rows = rows_of(tmp_path / "far", {1: THU}, {"volume": far + beyond})
    # Segment 5 is digitized away from 100; eastbound still heads towards it.
    assert rows[1, "W", "through"].midblock_approach_volume == 120
    assert rows[1, "W", "through"].midblock_approach_km == pytest.approx(0.4, abs=0.01)
    touching = midblock_bins(22, "1", "1995-06-01", 8, "EB", 7)
    rows = rows_of(tmp_path / "near", {1: THU}, {"volume": far + touching})
    assert rows[1, "W", "through"].midblock_approach_volume == 28  # older but nearer
    rows = rows_of(tmp_path / "beyond", {1: THU}, {"volume": beyond})
    assert str(rows[1, "W", "through"].midblock_approach_volume) == "nan"


def test_only_counts_that_ended_before_the_example(tmp_path: Path) -> None:
    rows = rows_of(tmp_path, {1: "2009-06-03", 2: THU}, {"volume": [
        *midblock_bins(30, "1", "2008-06-03", 8, "EB", 10),
        *midblock_bins(31, "1", "2009-06-02", 8, "EB", 20),
        # The same count's second day is the first example's own date.
        *midblock_bins(31, "1", "2009-06-03", 8, "EB", 40),
    ]})  # fmt: skip
    assert rows[1, "W", "through"].midblock_approach_volume == 40
    assert rows[2, "W", "through"].midblock_approach_volume == 120  # both days' mean
    assert (
        str(rows[2, "W", "through"].midblock_approach_count_date)[:10] == "2009-06-03"
    )


def test_weekends_and_weekdays_dont_mix(tmp_path: Path) -> None:
    rows = rows_of(tmp_path, {1: THU, 2: SAT}, {"volume": [
        *midblock_bins(40, "1", "2009-06-05", 8, "EB", 20),  # a Friday
        *midblock_bins(40, "1", "2009-06-06", 8, "EB", 6),
    ]})  # fmt: skip
    assert rows[1, "W", "through"].midblock_approach_volume == 80
    assert rows[2, "W", "through"].midblock_approach_volume == 24


def test_unusable_counts_fall_back_to_the_next(tmp_path: Path) -> None:
    good = midblock_bins(50, "5", "2009-06-02", 8, "EB", 30)
    rows = rows_of(tmp_path, {1: THU}, {"volume": [
        *good,
        *midblock_bins(51, "1", "2009-06-01", 8, "EB", 0),  # recorded nothing all day
        *midblock_bins(52, "1", "2009-06-02", 8, "EB", 20, bins=3),  # part of an hour
        *midblock_bins(53, "1", "2009-06-03", 7, "EB", 20),  # another hour
        *midblock_bins(54, "1", "2009-06-04", 8, "EB", 10),
        *midblock_bins(54, "1", "2009-06-04", 9, "EB", 1400),  # 5,600 in an hour
        *midblock_bins(55, "1", "2009-06-05", 8, "NULL", 20),
        *midblock_bins(56, "1", "2009-06-05", 8, "NB", 20),  # across the street
    ]})  # fmt: skip
    assert rows[1, "W", "through"].midblock_approach_volume == 120


def test_speed_and_class_files_sum_their_columns(tmp_path: Path) -> None:
    rows = rows_of(tmp_path, {1: THU}, {
        "speed": midblock_bins(60, "1", "2009-06-02", 8, "EB", 20),
        "class": midblock_bins(61, "2", "2009-06-02", 8, "EB", 15),
    })  # fmt: skip
    assert rows[1, "W", "through"].midblock_approach_volume == 80
    assert rows[1, "W", "through"].midblock_exit_volume == 60


def test_without_midblock_counts_the_columns_are_blank(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = rows_of(tmp_path, {1: THU}, None)
    assert str(rows[1, "W", "through"].midblock_approach_volume) == "nan"
    assert "the midblock columns are blank" in capsys.readouterr().out
