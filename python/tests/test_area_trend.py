"""Issue #33's growth factor and area trend at the examples seam.

The fixture network (north is up; 161 m a column, 222 m a row)::

                C
                |
        B ----- T ----- A ---------------------------- Z   (A to Z: about 2.4 km)
                |
                D

T is the intersection under test: counted 2019-05-07 (40 an hour northbound
through) and 2023-05-02. A, B and C were counted on 2019-05-01, within a year of
T's 2019 count (40 each), and on 2022-05-03 (A 80, B 60, C 120: ratios 2, 1.5
and 3), then on T's 2023 date and in 2024 with 400, which must never be read.
Z, beyond 2 km by road, changed 100-fold. D is never counted.
"""

import json
from pathlib import Path

import duckdb
import pytest

from centreline_fixtures import intersection_row, segment_row, write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_signals import STUDY_AREA, signal_row, write_signals
from test_network_features import split_file
from timing_fixtures import write_timing_fixture
from tmc_fixtures import tmc_row, write_tmc
from traffic_sim.examples import examples
from traffic_sim.pipeline import build

X0, Y0 = -79.37, 43.65
NODES = {
    "3000": (X0, Y0),  # T
    "3001": (X0 + 0.002, Y0),  # A
    "3002": (X0 - 0.002, Y0),  # B
    "3003": (X0, Y0 + 0.002),  # C
    "3004": (X0, Y0 - 0.002),  # D
    "3005": (X0 + 0.032, Y0),  # Z
}
T, A, B, C, Z = 3000, 3001, 3002, 3003, 3005


def road(segment_id: str, name: str, a: str, b: str) -> dict:
    return segment_row(segment_id, name, a, b, "", "", "201300", "Minor Arterial",
                       [list(NODES[a]), list(NODES[b])])  # fmt: skip


SEGMENTS = [
    road("31", "East St", "3000", "3001"),
    road("32", "East St", "3001", "3005"),
    road("33", "West St", "3000", "3002"),
    road("34", "North St", "3000", "3003"),
    road("35", "South St", "3000", "3004"),
]
INTERSECTIONS = [
    intersection_row(cid, f"{cid}1", f"Node {cid}", "MJRSL", "", "1", "", lon, lat)
    for cid, (lon, lat) in NODES.items()
]


def count(count_id: str, day: str, cid: int, per_bin: int) -> list[dict]:
    """08:00 to 09:00, ``per_bin`` northbound through cars every 15 minutes."""
    lon, lat = NODES[str(cid)]
    c = {"count_id": count_id, "count_date": day, "location_name": count_id,
         "longitude": str(lon), "latitude": str(lat), "centreline_type": "2",
         "centreline_id": str(cid), "px": ""}  # fmt: skip
    bins = [("08:00", "08:15"), ("08:15", "08:30"), ("08:30", "08:45"),
            ("08:45", "09:00")]  # fmt: skip
    return [tmc_row(c, start, end, s_appr_cars_t=per_bin) for start, end in bins]


ROWS = [
    *count("1", "2019-05-07", T, 10),
    *count("2", "2023-05-02", T, 10),
    *count("11", "2019-05-01", A, 10),
    *count("12", "2022-05-03", A, 20),  # x2
    *count("13", "2023-05-02", A, 100),  # on T's date: never read
    *count("14", "2024-05-07", A, 100),
    *count("21", "2019-05-01", B, 10),
    *count("22", "2022-05-03", B, 15),  # x1.5
    *count("23", "2023-05-02", B, 100),
    *count("31", "2019-05-01", C, 10),
    *count("32", "2022-05-03", C, 30),  # x3
    *count("33", "2023-05-02", C, 100),
    *count("41", "2019-05-01", Z, 1),
    *count("42", "2022-05-03", Z, 100),  # x100, but too far
]


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build once; run examples with C in validation (``c_validation``), T in
    the location test set (``t_test``) and nothing held out (``free``)."""
    tmp_path = tmp_path_factory.mktemp("area_trend")
    study_area = tmp_path / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir, raw_dir = tmp_path / "data", tmp_path / "data" / "raw"
    write_signals(raw_dir, [signal_row("0002", X0, Y0, "TransSuite", "SA1",
                                       node_id="3000")])  # fmt: skip
    write_centreline(raw_dir, segments=SEGMENTS, intersections=INTERSECTIONS)
    write_tmc(raw_dir, "tmc_raw_data_2010_2019.csv", "2026-11-21", ROWS)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir, [("1", "A Station - Northbound Platform", X0, Y0 + 0.047)])
    history = tmp_path / "layout_history.yaml"
    history.write_text("[]")
    build(raw_dir, data_dir, study_area=study_area, layout_history=history)
    for name, test_ids, validation_ids in [
        ("c_validation", [], [C]),
        ("t_test", [T], []),
        ("free", [], []),
    ]:
        split = split_file(tmp_path / f"{name}.yaml", test_ids, validation_ids)
        examples(data_dir, tmp_path / name, split)
    return tmp_path


def feature(made: Path, run: str, count_id: int, column: str):
    [(value,)] = duckdb.connect().execute(f"""
        SELECT DISTINCT {column} FROM '{made / run / "examples.parquet"}'
        WHERE count_id = {count_id} AND approach = 'S' AND movement = 'through'
        """).fetchall()
    return value


def test_area_trend_is_the_median_change_at_three_or_more_neighbours(
    made: Path,
) -> None:
    # A, B and C: ratios 2, 1.5 and 3; Z is beyond 2 km by road.
    assert feature(made, "free", 2, "area_trend") == 2.0
    # C held out leaves two neighbours: too few.
    assert feature(made, "c_validation", 2, "area_trend") is None


def test_area_trend_reads_nothing_dated_on_or_after_the_example(made: Path) -> None:
    # 2022's counts, not those on T's 2023 date or in 2024 (which give 10).
    assert str(feature(made, "free", 2, "area_trend_source_date")) == "2022-05-03"
    assert feature(made, "free", 2, "area_trend_neighbour_ids") == [A, B, C]
    # T's first count has no earlier count to anchor on.
    assert feature(made, "free", 1, "area_trend") is None


def test_growth_adjusted_last_volume_scales_the_last_volume_by_the_area_trend(
    made: Path,
) -> None:
    assert feature(made, "free", 2, "last_volume") == 40
    assert feature(made, "free", 2, "growth_adjusted_last_volume") == 80
    assert feature(made, "c_validation", 2, "growth_adjusted_last_volume") is None


def test_never_counted_intersections_get_the_recent_area_trend(made: Path) -> None:
    # At a location test intersection, T's own last count must stay unknown,
    # so the anchored trend is blank; the recent one needs only neighbours:
    # each neighbour's latest count before the example over its one before.
    assert feature(made, "t_test", 2, "area_trend") is None
    assert feature(made, "t_test", 2, "growth_adjusted_last_volume") is None
    assert feature(made, "t_test", 2, "recent_area_trend") == 2.0
    assert str(feature(made, "t_test", 2, "recent_area_trend_source_date")) == (
        "2022-05-03"
    )
    assert feature(made, "t_test", 2, "recent_area_trend_neighbour_ids") == [A, B, C]
    assert feature(made, "c_validation", 2, "recent_area_trend") is None
    # In 2019 each neighbour has one earlier count: no change to measure.
    assert feature(made, "free", 1, "recent_area_trend") is None
