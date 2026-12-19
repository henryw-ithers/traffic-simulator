"""Examples seam tests for the bike lane features (issue #47, spec #40).

A four-way intersection, 100 at (-79.37, 43.65): Queen St W runs west to 101
and east to 102, Side St north to 103 and south to 104. Bikeways from the
City's Cycling Network, drawn about 1 m off the Centreline:

- the west leg (101 to 100): a cycle track installed in 2015 and upgraded in
  2020;
- the east leg (100 to 102): sharrows labelled installed in 2001 (the City's
  label for "2001 or earlier");
- the south leg (104 to 100): a buffered bike lane installed in 2010 and
  converted from shared to dedicated space in 2018 (``CONVERTED``);
- the north leg, only about 22 m long, has none of its own: a multi-use trail
  crosses it at right angles halfway along, and Queen St W's bikeways pass
  within 20 m of its whole length.

One count a year in 2000, 2001, 2002, 2009, 2014, 2015, 2017, 2018, 2020 and
2023, each on 1 June at 08:00.
"""

import json
from pathlib import Path

import duckdb
import pytest

from centreline_fixtures import intersection_row, segment_row, write_centreline
from cycling_fixtures import bikeway_row, write_cycling_network
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_signals import STUDY_AREA, signal_row, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import tmc_row, write_tmc
from traffic_sim.examples import examples
from traffic_sim.pipeline import build

CENTRE = (-79.37, 43.65)
# The north leg is short (about 22 m), as at a jog.
ENDS = {"101": (-79.38, 43.65), "102": (-79.36, 43.65), "103": (-79.37, 43.6502),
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

OFF = 0.00001  # about 1 m
BIKEWAYS = [
    bikeway_row("1", "Queen St W", "2015", "Cycle Track",
                [[-79.38, 43.65 + OFF], [-79.37, 43.65 + OFF]], upgraded="2020"),
    bikeway_row("2", "Queen St W", "2001", "Sharrows",
                [[-79.37, 43.65 - OFF], [-79.36, 43.65 - OFF]],
                infra_low="Sharrows"),
    bikeway_row("3", "Side St", "2010", "Bike Lane - Buffered",
                [[-79.37 + OFF, 43.64], [-79.37 + OFF, 43.65]], converted="2018"),
    bikeway_row("4", "Crossing Trail", "2005", "Multi-Use Trail",
                [[-79.375, 43.6501], [-79.365, 43.6501]]),
]  # fmt: skip
YEARS = [2000, 2001, 2002, 2009, 2014, 2015, 2017, 2018, 2020, 2023]


def count(year: int) -> dict:
    return {"count_id": str(year), "count_date": f"{year}-06-01",
            "location_name": "Queen / Side", "longitude": str(CENTRE[0]),
            "latitude": str(CENTRE[1]), "centreline_type": "2",
            "centreline_id": "100", "px": "0002"}  # fmt: skip


def hour(c: dict) -> list[dict]:
    return [
        tmc_row(c, f"08:{m:02d}", f"{8 + (m + 15) // 60:02d}:{(m + 15) % 60:02d}",
                w_appr_cars_t=10)
        for m in (0, 15, 30, 45)
    ]  # fmt: skip


def write_world(tmp: Path) -> Path:
    """Build the world under ``tmp``; returns its examples table."""
    study_area = tmp / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir, raw_dir = tmp / "data", tmp / "data" / "raw"
    write_signals(raw_dir, [signal_row("0002", *CENTRE, "TransSuite", "SA1",
                                       node_id="100")])  # fmt: skip
    write_centreline(raw_dir, segments=SEGMENTS, intersections=INTERSECTIONS)
    write_tmc(raw_dir, "tmc_raw_data_2000_2029.csv", "2026-11-21",
              [row for year in YEARS for row in hour(count(year))])  # fmt: skip
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir)
    write_cycling_network(raw_dir, BIKEWAYS)
    build(raw_dir, data_dir, study_area=study_area)
    examples(data_dir, data_dir / "marts")
    return data_dir / "marts" / "examples.parquet"


@pytest.fixture(scope="module")
def rows(tmp_path_factory: pytest.TempPathFactory) -> dict[tuple[int, str], tuple]:
    """``bike_facility`` and its source year by (count year, approach)."""
    made = write_world(tmp_path_factory.mktemp("bike_lanes"))
    found = duckdb.sql(f"""
        SELECT DISTINCT year, approach, bike_facility, bike_facility_known_from
        FROM '{made}'
        """).fetchall()
    assert len(found) == len({row[:2] for row in found})
    return {row[:2]: row[2:] for row in found}


@pytest.fixture(scope="module")
def facility(rows: dict) -> dict[tuple[int, str], str]:
    return {key: kind for key, (kind, _) in rows.items()}


def test_each_approach_gets_the_facility_on_its_own_leg(facility: dict) -> None:
    assert facility[2023, "W"] == "cycle track"
    assert facility[2023, "E"] == "shared"
    assert facility[2023, "S"] == "buffered lane"
    # The trail crosses the short north leg, and the cross street's bikeways
    # pass near it; none runs along it.
    assert facility[2023, "N"] == "none"


def test_a_facility_is_absent_before_its_install_year_and_blank_in_it(
    facility: dict,
) -> None:
    assert facility[2014, "W"] == "none"
    assert facility[2015, "W"] is None
    assert facility[2009, "S"] == "none"


def test_facilities_labelled_2001_are_blank_in_2001_or_earlier(
    facility: dict,
) -> None:
    assert facility[2000, "E"] is None
    assert facility[2001, "E"] is None
    assert facility[2002, "E"] == "shared"


def test_between_install_and_upgrade_the_type_is_unknown(facility: dict) -> None:
    unknown = "bike route, earlier type unknown"
    assert facility[2017, "W"] == unknown
    assert facility[2020, "W"] is None  # the upgrade year itself
    # A conversion from shared to dedicated space is a change of type too.
    assert facility[2014, "S"] == unknown
    assert facility[2018, "S"] is None
    assert facility[2020, "S"] == "buffered lane"


def test_the_year_a_facility_rests_on_is_recorded_for_the_leak_audit(
    rows: dict,
) -> None:
    assert rows[2017, "W"][1] == 2015  # installed; its earlier type unknown
    assert rows[2023, "W"][1] == 2020  # today's type, from the upgrade
    assert rows[2023, "S"][1] == 2018  # from the conversion
    assert rows[2023, "E"][1] == 2001
    assert rows[2014, "W"][1] is None  # not installed yet
    assert rows[2023, "N"][1] is None  # no bikeway
