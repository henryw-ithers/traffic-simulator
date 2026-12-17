"""Examples seam tests for the trip-generator group (issue #42, part 2b on #40).

One intersection, 100 at (-79.37, 43.65), and a hand-made trip-generator file
whose places sit due north or south of it (0.001 degrees of latitude is about
111 m):

- A, score 2, 333 m north, no dates: open since before 1984.
- B, score 3, 1.11 km north, opened 2015-06-01.
- C, score 6, 1.67 km south, no opening date, closed in 2020 (year only).
- D, score 8, 3.33 km north, no dates: outside both radii.
- E, score 5, 444 m south, opened in 2016 (year only).
- F, an event venue 111 m north with no score.
- G, score 1, 222 m north, with Green P parking listed beside it.

Counts on Tuesdays 1990-05-01, 2014-05-06, 2016-05-03, 2017-05-02 and
2021-05-04, 08:00.

A year-only date is read so that a place counts only while certainly open: it
opens on the first day after its year (E counts from 2017-01-01) and closes on
the first day of its year (C stops on 2020-01-01).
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
from traffic_sim.examples import examples
from traffic_sim.pipeline import build

LON, LAT = -79.37, 43.65
ENDS = {"101": (LON - 0.01, LAT), "102": (LON + 0.01, LAT)}
INTERSECTIONS = [
    intersection_row(cid, f"{cid}1", f"Intersection {cid}", "MJRSL", "", "1", "",
                     lon, lat)
    for cid, (lon, lat) in {"100": (LON, LAT), **ENDS}.items()
]  # fmt: skip
SEGMENTS = [
    segment_row("1", "Main St", "101", "100", "", "", "201200", "Major Arterial",
                [list(ENDS["101"]), [LON, LAT]]),
    segment_row("2", "Main St", "100", "102", "", "", "201200", "Major Arterial",
                [[LON, LAT], list(ENDS["102"])]),
]  # fmt: skip

HEADER = (
    "name,category,kind,latitude,longitude,impact_score,nearby_public_parking,"
    "opened,closed,source_url\n"
)
PLACES = [
    # name, kind, degrees of latitude from the intersection, score, parking,
    # opened, closed
    ("A", "daily", 0.003, "2.0", "", "", ""),
    ("B", "daily", 0.010, "3.0", "", "2015-06-01", ""),
    ("C", "daily", -0.015, "6.0", "", "", "2020"),
    ("D", "daily", 0.030, "8.0", "", "", ""),
    ("E", "daily", -0.004, "5.0", "", "2016", ""),
    ("F", "event_venue", 0.001, "", "", "", ""),
    ("G", "daily", 0.002, "1.0", "Green P 1 Fixture St (620, 60 m)", "", ""),
]


def places_csv() -> str:
    return HEADER + "".join(
        f'{name},mall,{kind},{LAT + dlat},{LON},{score},"{parking}",'
        f"{opened},{closed},https://example.org/{name}\n"
        for name, kind, dlat, score, parking, opened, closed in PLACES
    )


DAYS = ["1990-05-01", "2014-05-06", "2016-05-03", "2017-05-02", "2021-05-04"]


def count(count_id: str, day: str) -> dict:
    return {"count_id": count_id, "count_date": day, "location_name": "Count",
            "longitude": str(LON), "latitude": str(LAT), "centreline_type": "2",
            "centreline_id": "100", "px": "0002"}  # fmt: skip


def hour(c: dict) -> list[dict]:
    return [
        tmc_row(c, f"08:{m:02d}", f"{8 + (m + 15) // 60:02d}:{(m + 15) % 60:02d}",
                n_appr_cars_t=10)
        for m in (0, 15, 30, 45)
    ]  # fmt: skip


COLUMNS = [
    "trip_generator_impact_500m",
    "trip_generator_impact_2km",
    "major_trip_generator_km",
]


@pytest.fixture(scope="module")
def by_date(tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict]:
    """The north through row of each count, keyed by count date."""
    tmp = tmp_path_factory.mktemp("trip_generators")
    study_area = tmp / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir, raw_dir = tmp / "data", tmp / "data" / "raw"
    write_signals(raw_dir, [signal_row("0002", LON, LAT, "TransSuite", "SA1",
                                       node_id="100")])  # fmt: skip
    write_centreline(raw_dir, segments=SEGMENTS, intersections=INTERSECTIONS)
    rows = [row for i, day in enumerate(DAYS) for row in hour(count(str(i), day))]
    write_tmc(raw_dir, "tmc_raw_data_2010_2019.csv", "2026-11-21", rows)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir, [("1", "Union Station - Subway Platform", -79.38, 43.645)])
    history = tmp / "layout_history.yaml"
    history.write_text("[]\n")
    build(raw_dir, data_dir, study_area=study_area, layout_history=history)
    places = tmp / "trip_generators.csv"
    places.write_text(places_csv(), encoding="utf-8")
    examples(data_dir, tmp / "examples", trip_generators=places)
    result = duckdb.connect().execute(f"""
        SELECT count_date, {", ".join(COLUMNS)}
        FROM '{tmp / "examples" / "examples.parquet"}'
        WHERE approach = 'N' AND movement = 'through'
        """)
    names = [column[0] for column in result.description]
    return {str(r[0]): dict(zip(names, r, strict=True)) for r in result.fetchall()}


def impacts(row: dict) -> tuple[float, float]:
    return (
        round(row["trip_generator_impact_500m"], 6),
        round(row["trip_generator_impact_2km"], 6),
    )


def test_a_blank_opening_date_means_open_since_before_1984(
    by_date: dict[str, dict],
) -> None:
    # 1990: A (2) and G (1) within 500 m; C (6) too within 2 km; D is 3.33 km
    # away. B and E hadn't opened. F has no score.
    assert impacts(by_date["1990-05-01"]) == (3.0, 9.0)


def test_a_place_counts_only_from_its_opening_date(by_date: dict[str, dict]) -> None:
    assert impacts(by_date["2014-05-06"]) == (3.0, 9.0)
    # B opened 2015-06-01: within 2 km from then on.
    assert impacts(by_date["2016-05-03"]) == (3.0, 12.0)
    # E's "2016" counts from 2017-01-01: not in 2016, in 2017.
    assert impacts(by_date["2017-05-02"]) == (8.0, 17.0)


def test_a_closed_place_stops_counting(by_date: dict[str, dict]) -> None:
    # C's "2020" stops it from 2020-01-01: 2021 has A, B, E and G.
    assert impacts(by_date["2021-05-04"]) == (8.0, 11.0)


def test_distance_to_the_nearest_open_place_scoring_5_or_more(
    by_date: dict[str, dict],
) -> None:
    km = {day: round(r["major_trip_generator_km"], 2) for day, r in by_date.items()}
    # C (1.67 km) until E (exactly 5, 444 m) opens; C's closing leaves E.
    assert km == {
        "1990-05-01": 1.67,
        "2014-05-06": 1.67,
        "2016-05-03": 1.67,
        "2017-05-02": 0.44,
        "2021-05-04": 0.44,
    }


def test_green_p_parking_is_not_added_to_any_score(by_date: dict[str, dict]) -> None:
    # G scores 1 with 620 Green P spaces listed beside it; only the 1 counts.
    assert by_date["1990-05-01"]["trip_generator_impact_500m"] == pytest.approx(3.0)
