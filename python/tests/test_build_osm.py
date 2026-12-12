"""Build seam tests for OpenStreetMap staging (#26).

The extract is a hand-made ``.osm.pbf`` beside the Centreline fixture: Jarvis
St (segment 1001) runs from intersection 100 at (-79.37, 43.65) to 200 at
(-79.35, 43.69). The fixture Study Area is lon -79.40..-79.30, lat 43.60..43.70.
"""

import csv
from datetime import date
from pathlib import Path

import pytest

from centreline_fixtures import write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import EXTRACT_TIMESTAMP, write_extract, write_snapshot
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


def test_snapshots_date_each_restriction_and_oneway_tag_to_the_year(
    tmp_path: Path, study_area: Path
) -> None:
    raw_dir = tmp_path / "raw"
    write_signals(raw_dir, [signal_row("0002", -79.37, 43.65, "TransSuite", "SA1")])
    write_centreline(raw_dir)
    write_tmc_fixture(raw_dir)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir, NODES, WAYS, RELATIONS)
    write_gtfs(raw_dir)
    jarvis, front, outside = WAYS[0], WAYS[1], WAYS[2]
    one_way = {**jarvis[2], "oneway": "yes"}
    members = RELATIONS[0][1]
    right = {"type": "restriction", "restriction": "no_right_turn"}
    write_snapshot(raw_dir, 2014, NODES, [
        (10, jarvis[1], one_way), front,
        (12, outside[1], {"highway": "primary", "oneway": "yes"}),
    ])  # fmt: skip
    # Jarvis loses its oneway tag in 2016; restriction 20 appears as a right-turn
    # ban, then becomes today's left-turn ban by 2018.
    write_snapshot(raw_dir, 2016, NODES, [jarvis, front], [(20, members, right)])
    write_snapshot(raw_dir, 2018, NODES, [(10, jarvis[1], one_way), front],
                   RELATIONS[:1])  # fmt: skip
    build(raw_dir, tmp_path / "out", study_area=study_area)
    table = tmp_path / "out" / "staged" / "osm_first_seen.parquet"
    rows = query(f"""
        SELECT history, osm_type, osm_id, first_seen, last_seen, tags_since, value,
            provenance
        FROM '{table}' ORDER BY history
        """)
    provenance = [
        {"dataset": "geofabrik-ontario", "download_date": date(2026, 12, 8)},
        {"dataset": "geofabrik-ontario-snapshots", "download_date": date(2026, 12, 8)},
    ]
    assert rows == [
        # Today's extract has Jarvis two-way; oneway=yes last seen in 2018, and
        # since 2018 after the gap in 2016.
        ("oneway", "way", 10, date(2014, 1, 1), date(2018, 1, 1), date(2018, 1, 1),
         "yes", provenance),
        # In every snapshot from 2016 and in today's extract (2026-12-07), with
        # today's tags since 2018.
        ("turn_restrictions", "relation", 20, date(2016, 1, 1), date(2026, 12, 7),
         date(2018, 1, 1), "no_left_turn", provenance),
    ]  # fmt: skip


def test_without_snapshots_the_build_skips_first_seen_dates(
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
