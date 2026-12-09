"""Build seam tests for OpenStreetMap staging (#26).

The extract is a hand-made ``.osm.pbf`` beside the Centreline fixture: Jarvis
St (segment 1001) runs from intersection 100 at (-79.37, 43.65) to 200 at
(-79.35, 43.69). The fixture Study Area is lon -79.40..-79.30, lat 43.60..43.70.
"""

import csv
from datetime import date, datetime
from pathlib import Path

import pytest

from centreline_fixtures import write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import EXTRACT_TIMESTAMP, write_extract, write_history
from test_build_signals import query, signal_row, study_area, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import write_tmc_fixture
from traffic_sim.coverage import coverage
from traffic_sim.pipeline import build

__all__ = ["study_area"]

NODES = [
    (1, -79.3701, 43.65),  # Jarvis St, about 8 m west of the Centreline
    (2, -79.3501, 43.69),
    (3, -79.36, 43.65),  # Front St E, east from Jarvis
    (4, -79.37003, 43.65),  # a sidewalk closer to the Centreline than the road
    (5, -79.35003, 43.69),
    (6, -80.50, 43.00),  # far outside the Study Area
    (7, -80.49, 43.00),
]
WAYS = [
    (
        10,
        [1, 2],
        {"highway": "primary", "name": "Jarvis Street", "lanes": "4", "maxspeed": "50"},
    ),
    (11, [1, 3], {"highway": "secondary", "name": "Front Street East"}),
    (12, [6, 7], {"highway": "primary"}),
    (13, [4, 5], {"highway": "footway"}),
]
RELATIONS = [
    (
        20,
        [("w", 10, "from"), ("n", 1, "via"), ("w", 11, "to")],
        {"type": "restriction", "restriction": "no_left_turn"},
    ),
    (
        21,
        [("w", 12, "from"), ("n", 6, "via"), ("w", 12, "to")],
        {"type": "restriction", "restriction": "no_u_turn"},
    ),
]


@pytest.fixture
def built(tmp_path: Path, study_area: Path) -> Path:
    raw_dir = tmp_path / "raw"
    write_signals(raw_dir, [signal_row("0002", -79.37, 43.65, "TransSuite", "SA1")])
    write_centreline(raw_dir)
    write_tmc_fixture(raw_dir)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir, NODES, WAYS, RELATIONS)
    write_gtfs(raw_dir)
    build(raw_dir, tmp_path / "out", study_area=study_area)
    return tmp_path / "out" / "staged"


def test_ways_inside_the_study_area_are_staged_with_tags_and_provenance(
    built: Path,
) -> None:
    rows = query(f"""
        SELECT osm_way_id, highway, name, tags['lanes'], ST_NPoints(geometry),
            osm_timestamp, provenance
        FROM '{built / "osm_ways.parquet"}' ORDER BY osm_way_id
        """)
    assert [row[:5] for row in rows] == [
        (10, "primary", "Jarvis Street", "4", 2),
        (11, "secondary", "Front Street East", None, 2),
        (13, "footway", None, None, 2),
    ]
    assert str(rows[0][5]).startswith(EXTRACT_TIMESTAMP[:10])
    assert rows[0][6] == [
        {"dataset": "geofabrik-ontario", "download_date": date(2026, 12, 8)}
    ]


def test_each_centreline_road_segment_gets_the_parallel_road_nearest_it(
    built: Path,
) -> None:
    # Not the closer sidewalk, not the cross street; the trail isn't a road.
    rows = query(f"""
        SELECT centreline_segment_id, osm_way_id, round(match_distance_m)
        FROM '{built / "osm_segment_ways.parquet"}'
        """)
    assert rows == [(1001, 10, 8)]


def test_turn_restrictions_are_joined_to_the_intersection_at_their_via_node(
    built: Path,
) -> None:
    rows = query(f"""
        SELECT osm_relation_id, restriction, from_way_id, via_node_id, to_way_id,
            centreline_intersection_id
        FROM '{built / "osm_turn_restrictions.parquet"}'
        """)
    assert rows == [(20, "no_left_turn", 10, 1, 11, 100)]


def test_first_seen_dates_come_from_the_full_history_extract(
    tmp_path: Path, study_area: Path
) -> None:
    raw_dir = tmp_path / "raw"
    write_signals(raw_dir, [signal_row("0002", -79.37, 43.65, "TransSuite", "SA1")])
    write_centreline(raw_dir)
    write_tmc_fixture(raw_dir)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir, NODES, WAYS, RELATIONS)
    write_gtfs(raw_dir)
    ban = {"type": "restriction", "restriction": "no_left_turn"}
    road = {"highway": "primary"}
    write_history(raw_dir, ways=[
        (10, 1, "2012-05-05", True, road),
        (10, 2, "2014-06-01", True, {**road, "oneway": "yes"}),
        (10, 3, "2020-02-02", True, {**road, "oneway": "no"}),
        (10, 4, "2021-01-01", True, {**road, "oneway": "no", "lanes": "2"}),
        # Outside the Study Area: the current extract doesn't keep it.
        (12, 1, "2013-01-01", True, {**road, "oneway": "yes"}),
    ], relations=[
        (20, 1, "2015-03-01T10:00:00", True, ban),
        (20, 2, "2019-06-01", True, {**ban, "note": "x"}),
        # Deleted before today's map: not a current restriction.
        (99, 1, "2016-01-01", True, ban),
        (99, 2, "2018-01-01", False, {}),
    ])  # fmt: skip
    build(raw_dir, tmp_path / "out", study_area=study_area)
    table = tmp_path / "out" / "staged" / "osm_first_seen.parquet"
    rows = query(f"""
        SELECT history, osm_type, osm_id, first_seen, last_changed, value, provenance
        FROM '{table}' ORDER BY history
        """)
    history = [
        {"dataset": "geofabrik-ontario-history", "download_date": date(2026, 12, 8)}
    ]
    assert rows == [
        # oneway first tagged in 2014, changed to no in 2020; lanes isn't a change.
        ("oneway", "way", 10, datetime(2014, 6, 1), datetime(2020, 2, 2), "no",
         history),
        # A restriction's change is a change to its restriction tags only.
        ("turn_restrictions", "relation", 20, datetime(2015, 3, 1, 10),
         datetime(2015, 3, 1, 10), "no_left_turn", history),
    ]  # fmt: skip
    # Internal extracts name their contributors; none of that is staged.
    columns = query(f"SELECT name FROM parquet_schema('{table}')")
    assert not {"user", "uid", "changeset"} & {name for (name,) in columns}


def test_without_the_history_extract_the_build_skips_first_seen_dates(
    built: Path,
) -> None:
    assert not (built / "osm_first_seen.parquet").exists()


def test_coverage_reports_tag_shares_over_study_area_approaches(
    built: Path, tmp_path: Path, study_area: Path
) -> None:
    # Jarvis St (segment 1001) gives two approaches, at 100 (signalized) and
    # 200; both match way 10, tagged lanes and maxspeed but not the rest.
    coverage(built.parent, tmp_path / "coverage", study_area=study_area)
    with (tmp_path / "coverage" / "osm_coverage.csv").open(encoding="utf-8") as f:
        rows = {(r["measure"], r["group"]): r["value"] for r in csv.DictReader(f)}
    assert rows[("approaches", "all")] == "2"
    assert rows[("approaches", "signalized")] == "1"
    assert rows[("approaches", "Major Arterial")] == "2"
    assert rows[("matched_percent", "all")] == "100.0"
    assert rows[("lanes_percent", "all")] == "100.0"
    assert rows[("maxspeed_percent", "signalized")] == "100.0"
    for tag in ("turn_lanes", "parking", "oneway"):
        assert rows[(f"{tag}_percent", "all")] == "0.0"
    assert rows[("turn_restriction_relations", "within_buffer")] == "1"
    assert rows[("turn_restriction_relations", "at_study_area_intersection")] == "1"
