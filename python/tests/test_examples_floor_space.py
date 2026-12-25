"""Examples seam tests for floor space (issue #44, group 3 of #40).

One four-way intersection, 100 at (-79.37, 43.65), and buildings around it in
the City's yearly 3D Massing snapshots (2016 to 2025, none for 2024). The
massing has heights but no storeys and no use attribute, so a building's floor
space is its footprint area times its height over 3 m a storey:

- A, 100 m east, 20 x 20 m and 9 m high: 1,200 m², in every snapshot.
- B, 490 m north, 10 x 10 m and 30 m high: 1,000 m², in every snapshot. Its
  footprint reaches past 500 m, but its centre is inside: counted whole.
- C, 510 m west, 40 x 40 m and 60 m high: its footprint reaches 490 m, but its
  centre is outside: never counted.
- G, 50 m north, 10 x 10 m and 3 m high: 100 m², demolished after 2021.
- D, 200 m south, 10 x 10 m and 6 m high: 200 m², from the 2023 snapshot.
- E, 300 m east, 10 x 10 m and 3 m high: 100 m², from the 2025 snapshot.

A count uses the latest snapshot published on or before its date (2016's on
2016-11-15, 2019's on 2019-11-07, 2021's on 2021-11-15, 2022's on 2022-11-30,
2023's on 2023-12-08). Counts at 08:00, by ID:

1. 2016-05-03: 2016's isn't published yet, so blank.
2. 2016-11-15: the day 2016's is published.
3. 2022-05-03: 2022's isn't published yet, so 2021's, with G.
4. 2022-12-06: 2022's, without G.
5. 2024-05-07: no 2024 snapshot, so 2023's.
6. 2019-11-06: 2019's shapefile is dated the day before, but it was published
   the day after, so 2018's.
"""

import json

import duckdb
import pytest

from centreline_fixtures import intersection_row, segment_row, write_centreline
from gtfs_fixtures import write_gtfs
from massing_fixtures import YEARS, offset, write_massing
from osm_fixtures import write_extract
from test_build_signals import STUDY_AREA, signal_row, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import tmc_row, write_tmc
from traffic_sim.examples import examples
from traffic_sim.pipeline import build
from traffic_sim.raw import BuildError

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


def building(east_m: float, north_m: float, width: float, depth: float, height: float):
    return (*offset(*CENTRE, east_m, north_m), width, depth, height)


A = building(100, 0, 20, 20, 9)
B = building(0, 490, 10, 10, 30)
C = building(-510, 0, 40, 40, 60)
G = building(0, 50, 10, 10, 3)
D = building(0, -200, 10, 10, 6)
E = building(300, 0, 10, 10, 3)


def snapshot(year: int) -> list:
    return (
        [A, B, C]
        + ([G] if year <= 2021 else [])
        + ([D] if year >= 2023 else [])
        + ([E] if year >= 2025 else [])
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


def write_world(tmp, massing: dict) -> tuple:
    study_area = tmp / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir, raw_dir = tmp / "data", tmp / "data" / "raw"
    write_signals(raw_dir, [signal_row("0002", *CENTRE, "TransSuite", "SA1",
                                       node_id="100")])  # fmt: skip
    write_centreline(raw_dir, segments=SEGMENTS, intersections=INTERSECTIONS)
    write_tmc(raw_dir, "tmc_raw_data_2010_2019.csv", "2026-11-21",
              hour(count("1", "2016-05-03"), 8)
              + hour(count("2", "2016-11-15"), 8)
              + hour(count("6", "2019-11-06"), 8))  # fmt: skip
    write_tmc(raw_dir, "tmc_raw_data_2020_2029.csv", "2026-11-21",
              hour(count("3", "2022-05-03"), 8)
              + hour(count("4", "2022-12-06"), 8)
              + hour(count("5", "2024-05-07"), 8))  # fmt: skip
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir)
    write_massing(raw_dir, massing)
    return raw_dir, data_dir, study_area


@pytest.fixture(scope="module")
def rows(tmp_path_factory: pytest.TempPathFactory) -> dict[int, dict]:
    tmp = tmp_path_factory.mktemp("floor_space")
    raw_dir, data_dir, study_area = write_world(
        tmp, {year: snapshot(year) for year in YEARS}
    )
    build(raw_dir, data_dir, study_area=study_area)
    examples(data_dir, tmp / "examples")
    result = duckdb.connect().execute(f"""
        SELECT count_id, floor_space_500m_m2,
            floor_space_snapshot_date::VARCHAR AS floor_space_snapshot_date,
            list_transform(provenance, lambda p: p.dataset) AS datasets
        FROM '{tmp / "examples" / "examples.parquet"}'
        WHERE approach = 'W' AND movement = 'through'
        """)
    names = [column[0] for column in result.description]
    return {row[0]: dict(zip(names, row, strict=True)) for row in result.fetchall()}


def test_floor_space_counts_whole_buildings_whose_centre_is_within_500_m(
    rows: dict[int, dict],
) -> None:
    # A, B and G: B whole though it reaches past 500 m; C not at all though it
    # reaches inside.
    assert rows[2]["floor_space_500m_m2"] == pytest.approx(1200 + 1000 + 100, rel=0.01)


def test_floor_space_uses_the_latest_snapshot_published_on_or_before_the_count(
    rows: dict[int, dict],
) -> None:
    dates = {c: row["floor_space_snapshot_date"] for c, row in rows.items()}
    assert dates == {
        1: None,
        2: "2016-11-15",
        3: "2021-11-15",
        4: "2022-11-30",
        5: "2023-12-08",
        6: "2018-11-14",
    }
    # Early 2022 still sees G; December 2022 doesn't, nor D, not yet built.
    assert rows[3]["floor_space_500m_m2"] == pytest.approx(1200 + 1000 + 100, rel=0.01)
    assert rows[4]["floor_space_500m_m2"] == pytest.approx(1200 + 1000, rel=0.01)
    # 2023's, with D but not 2025's E.
    assert rows[5]["floor_space_500m_m2"] == pytest.approx(1200 + 1000 + 200, rel=0.01)


def test_floor_space_is_blank_before_the_first_snapshot_is_published(
    rows: dict[int, dict],
) -> None:
    assert rows[1]["floor_space_500m_m2"] is None


def test_examples_record_the_massing_download(rows: dict[int, dict]) -> None:
    assert "3d-massing" in rows[2]["datasets"]


def test_build_refuses_massing_with_a_year_missing(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    tmp = tmp_path_factory.mktemp("floor_space_gap")
    raw_dir, data_dir, study_area = write_world(
        tmp, {year: snapshot(year) for year in YEARS if year != 2019}
    )
    with pytest.raises(BuildError, match="3DMassingShapefile_2019_WGS84.zip"):
        build(raw_dir, data_dir, study_area=study_area)
