"""Examples seam tests for the weather features (issue #48, part 2b of #40).

One signalized four-way intersection, counted 08:00 to 09:00 Toronto time on
six Tuesdays. Environment and Climate Change Canada stamps its hours in
standard time (EST, UTC-5) all year, and an hourly row's precipitation is the
hour ending at its stamp, so a count hour takes the row that closes it: 09:00
Toronto time, which is 09:00 EST in winter and 08:00 EST in summer.

- 1990-05-01: Pearson observed nothing that hour, so every column is blank.
- 2013-06-04 and 2013-07-09: either side of Pearson's handover from station
  5097 to 51459 in June 2013; both stations have rows on both days.
- 2014-11-04 (EST): snow falling, Toronto City rain and snow on the ground.
- 2015-03-03 (EST) and 2015-03-10 (EDT, after the 2015-03-08 change).
"""

import json
from pathlib import Path

import duckdb
import pytest

from centreline_fixtures import intersection_row, segment_row, write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_signals import STUDY_AREA, signal_row, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import tmc_row, write_tmc
from traffic_sim.examples import examples
from traffic_sim.pipeline import build
from weather_fixtures import write_climate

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

OLD, PEARSON, CITY = 5097, 51459, 31688
HOURS = [
    # An hour Pearson didn't observe at all (a short row): nothing is known,
    # not even whether it rained.
    (OLD, "1990-05-01 08:00", None, "", ""),
    # Either side of the handover. Before it, the old station's row; after
    # it, the new one's, whose blank description reads as not falling. Toronto
    # City's rain is blank before December 2013 whatever its file holds.
    (OLD, "2013-06-04 08:00", "15.0", "", "Rain"),
    (PEARSON, "2013-06-04 08:00", "99.0", "", "Clear"),
    (CITY, "2013-06-04 08:00", "20.0", "2.0", ""),
    (OLD, "2013-07-09 08:00", "99.0", "", "Rain"),
    (PEARSON, "2013-07-09 08:00", "22.0", "", ""),
    (CITY, "2013-07-09 08:00", "25.0", "0.0", ""),
    # Winter: 09:00 EST closes the 08:00 hour; 08:00 EST opens it.
    (PEARSON, "2014-11-04 08:00", "1.0", "", "Rain"),
    (PEARSON, "2014-11-04 09:00", "3.0", "", "Moderate Ice Pellets,Blowing Snow"),
    (CITY, "2014-11-04 08:00", "1.0", "0.2", ""),
    (CITY, "2014-11-04 09:00", "3.5", "1.4", ""),
    (PEARSON, "2015-03-03 08:00", "0.0", "", "Clear"),
    (PEARSON, "2015-03-03 09:00", "-10.0", "", "Blowing Snow,Ice Crystals"),
    (CITY, "2015-03-03 09:00", "-9.0", "0.0", ""),
    # Daylight time: 09:00 EDT is 08:00 EST.
    (PEARSON, "2015-03-10 08:00", "-2.5", "", ""),
    (PEARSON, "2015-03-10 09:00", "7.0", "", "Rain"),
    (CITY, "2015-03-10 08:00", "-2.0", "", ""),
    (CITY, "2015-03-10 09:00", "7.5", "3.0", ""),
]
DAYS = [
    # A blank depth on a day with another observation is no snow, at either
    # station; on a day with none (2015-03-03) it's unknown.
    (OLD, "2013-06-04", "", {"Mean Temp (°C)": "15.0"}),
    (PEARSON, "2013-06-04", "5", {}),
    (OLD, "2013-07-09", "5", {}),
    (PEARSON, "2013-07-09", "", {"Total Precip (mm)": "0.0"}),
    (PEARSON, "2014-11-04", "2", {}),
    (PEARSON, "2015-03-10", "12", {}),
    (PEARSON, "2015-03-03", "", {}),
]
COUNTS = {"1": "1990-05-01", "2": "2013-06-04", "3": "2013-07-09",
          "4": "2014-11-04", "5": "2015-03-03", "6": "2015-03-10"}  # fmt: skip
COLUMNS = ["temperature_c", "rain_or_snow_falling", "rain_mm", "snow_on_ground_cm"]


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


def make_world(tmp: Path) -> dict[int, dict]:
    study_area = tmp / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir, raw_dir = tmp / "data", tmp / "data" / "raw"
    write_signals(raw_dir, [signal_row("0002", *CENTRE, "TransSuite", "SA1",
                                       node_id="100")])  # fmt: skip
    write_centreline(raw_dir, segments=SEGMENTS, intersections=INTERSECTIONS)
    rows = [r for cid, day in COUNTS.items() for r in hour(count(cid, day), 8)]
    write_tmc(raw_dir, "tmc_raw_data_1990_1999.csv", "2026-11-21", rows[:4])
    write_tmc(raw_dir, "tmc_raw_data_2010_2019.csv", "2026-11-21", rows[4:])
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir, [("1", "Union Station - Subway Platform", -79.38, 43.645)])
    write_climate(raw_dir, HOURS, DAYS)
    build(raw_dir, data_dir, study_area=study_area)
    examples(data_dir, tmp / "examples")
    result = duckdb.connect().execute(f"""
        SELECT count_id, provenance, {", ".join(COLUMNS)}
        FROM '{tmp / "examples" / "examples.parquet"}'
        WHERE approach = 'W' AND movement = 'through'
        """)
    names = [column[0] for column in result.description]
    return {row[0]: dict(zip(names, row, strict=True)) for row in result.fetchall()}


@pytest.fixture(scope="module")
def rows(tmp_path_factory: pytest.TempPathFactory) -> dict[int, dict]:
    return make_world(tmp_path_factory.mktemp("weather"))


def weather(rows: dict[int, dict], count_id: int) -> tuple:
    return tuple(rows[count_id][c] for c in COLUMNS)


def test_standard_time_converts_to_toronto_time_across_daylight_saving(
    rows: dict[int, dict],
) -> None:
    # 08:00 to 09:00 EST: the 09:00 EST row. Blowing snow and ice crystals
    # aren't rain or snow falling; Toronto City measured no rain; no
    # observation of any kind in the day's record.
    assert weather(rows, 5) == (-10.0, False, 0.0, None)
    # 08:00 to 09:00 EDT, after the change: the 08:00 EST row, whose blank
    # description reads as not falling and whose rain amount is missing.
    assert weather(rows, 6) == (-2.5, False, None, 12.0)


def test_weather_falling_rain_amount_and_snow_on_the_ground(
    rows: dict[int, dict],
) -> None:
    assert weather(rows, 4) == (3.0, True, 1.4, 2.0)


def test_pearsons_two_records_join_at_the_june_2013_handover(
    rows: dict[int, dict],
) -> None:
    # 08:00 to 09:00 EDT is the 08:00 EST row. Toronto City's rain is blank
    # before December 2013.
    assert weather(rows, 2) == (15.0, True, None, 0.0)
    assert weather(rows, 3) == (22.0, False, None, 0.0)


def test_a_blank_snow_depth_is_0_unless_the_day_has_no_observation(
    rows: dict[int, dict],
) -> None:
    depth = {c: rows[c]["snow_on_ground_cm"] for c in (2, 3, 5)}
    assert depth == {2: 0.0, 3: 0.0, 5: None}


def test_an_hour_pearson_did_not_observe_is_blank(rows: dict[int, dict]) -> None:
    assert weather(rows, 1) == (None, None, None, None)


def test_provenance_names_the_climate_downloads(rows: dict[int, dict]) -> None:
    datasets = {(p["dataset"], str(p["download_date"])) for p in rows[4]["provenance"]}
    assert ("eccc-climate-hourly", "2026-12-14") in datasets
    assert ("eccc-climate-daily", "2026-12-14") in datasets
