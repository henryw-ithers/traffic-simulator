"""Examples seam tests for turn restrictions (issue #30, group 2 of #25).

Two four-legged intersections on a hand-made OpenStreetMap extract, with roads
running north, south, east and west from each via node:

- Intersection 100 at (-79.37, 43.65), no layout history.
  - Relation 20: no left turn from the south leg onto the west leg
    (northbound turning left), first seen in the history on 2021-06-01.
  - Relation 21: no right turn from the west leg onto the south leg
    (eastbound turning right), weekdays 07:00 to 09:00 only, first seen 2015.
  - Counts on Tuesday 2020-05-05 and Tuesday 2022-05-03, 08:00 and 11:00.
- Intersection 300 at (-79.33, 43.65), a layout change on 2021-01-01.
  - Relation 22: no straight on from the north leg onto the south leg, not in
    the history, so first seen no later than the extract (2026-12-07).
  - A count on Tuesday 2022-05-03 at 08:00.
"""

import json
from pathlib import Path

import duckdb
import pytest
import yaml

from centreline_fixtures import intersection_row, segment_row, write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract, write_history
from test_build_signals import STUDY_AREA, signal_row, write_signals
from test_examples import SOURCE, count
from timing_fixtures import write_timing_fixture
from tmc_fixtures import tmc_row, write_tmc
from traffic_sim.examples import examples
from traffic_sim.pipeline import build

INTERSECTIONS = [
    intersection_row(cid, f"{cid}1", f"Intersection {cid}", "MJRSL", "", "1", "",
                     lon, 43.65)
    for cid, lon in [("100", -79.37), ("300", -79.33)]
]  # fmt: skip
SEGMENTS = [
    segment_row("1", "Street 1", "100", "300", "", "", "201200", "Major Arterial",
                [[-79.37, 43.65], [-79.33, 43.65]]),  # fmt: skip
]

ARM = 0.005  # degrees from the via node to the end of each leg


def crossing(via: int, lon: float, first_way: int) -> tuple[list, list]:
    """A via node and four legs (ways N, S, E, W in that order) leaving it."""
    nodes = [(via, lon, 43.65)]
    ways = []
    for k, (dlon, dlat) in enumerate([(0, ARM), (0, -ARM), (ARM, 0), (-ARM, 0)]):
        nodes.append((via * 10 + k, lon + dlon, 43.65 + dlat))
        ways.append((first_way + k, [via, via * 10 + k], {"highway": "primary"}))
    return nodes, ways


def restriction(rid: int, from_way: int, via: int, to_way: int, **tags: str):
    members = [("w", from_way, "from"), ("n", via, "via"), ("w", to_way, "to")]
    return (rid, members, {"type": "restriction", **tags})


NODES_100, WAYS_100 = crossing(1, -79.37, 10)  # ways 10 N, 11 S, 12 E, 13 W
NODES_300, WAYS_300 = crossing(3, -79.33, 30)  # ways 30 N, 31 S, 32 E, 33 W
RELATIONS = [
    restriction(20, 11, 1, 13, restriction="no_left_turn"),
    restriction(21, 13, 1, 11, **{
        "restriction:conditional": "no_right_turn @ (Mo-Fr 07:00-09:00)"}),
    restriction(22, 30, 3, 31, restriction="no_straight_on"),
]  # fmt: skip
BAN = {"type": "restriction", "restriction": "no_left_turn"}
PEAK = {"type": "restriction", "restriction:conditional": "x"}
EVENTS = [
    {
        "id": "rebuild",
        "kind": "layout_change",
        "centreline_intersection_ids": [300],
        "start": "2021-01-01",
        "description": "Rebuilt.",
        "sources": [SOURCE],
    },
]
COUNTS = [
    count("1", "2020-05-05", "100", -79.37),
    count("2", "2022-05-03", "100", -79.37),
    count("3", "2022-05-03", "300", -79.33),
]


def hour(c: dict, start: int) -> list[dict]:
    return [
        tmc_row(c, f"{start:02}:{m:02}", f"{start + (m + 15) // 60:02}:{(m + 15) % 60:02}")
        for m in (0, 15, 30, 45)
    ]


@pytest.fixture(scope="module")
def rows(tmp_path_factory: pytest.TempPathFactory) -> dict:
    tmp_path = tmp_path_factory.mktemp("restrictions")
    study_area = tmp_path / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    write_signals(raw_dir, [signal_row("0002", -79.37, 43.65, "TransSuite", "SA1")])
    write_centreline(raw_dir, segments=SEGMENTS, intersections=INTERSECTIONS)
    tmc = hour(COUNTS[0], 8) + hour(COUNTS[0], 11) + hour(COUNTS[1], 8)
    tmc += hour(COUNTS[1], 11) + hour(COUNTS[2], 8)
    write_tmc(raw_dir, "tmc_raw_data_2020_2029.csv", "2026-11-21", tmc)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir, NODES_100 + NODES_300, WAYS_100 + WAYS_300, RELATIONS)
    write_history(raw_dir, relations=[
        (20, 1, "2021-06-01", True, BAN),
        (21, 1, "2015-01-01", True, PEAK),
    ])  # fmt: skip
    write_gtfs(raw_dir)
    history = tmp_path / "layout_history.yaml"
    history.write_text(yaml.safe_dump(EVENTS))
    build(raw_dir, data_dir, study_area=study_area, layout_history=history)
    examples(data_dir, tmp_path / "examples", layout_history=history)
    result = duckdb.connect().execute(f"""
        SELECT count_id, hour, approach, movement, turn_banned,
            turn_restriction_id, turn_restriction_known_from
        FROM '{tmp_path / "examples" / "examples.parquet"}'
        """)
    return {row[:4]: row[4:] for row in result.fetchall()}


def test_a_restriction_dated_after_a_count_leaves_it_unknown(rows: dict) -> None:
    # Northbound left at 100: first seen 2021-06-01.
    assert rows[(1, 8, "S", "left")][0] is None  # counted 2020
    assert rows[(2, 8, "S", "left")][:2] == (True, 20)  # counted 2022
    # Movements no restriction names are allowed, whatever the date.
    assert rows[(1, 8, "S", "through")] == (False, None, None)


def test_a_peak_only_ban_applies_only_in_its_hours(rows: dict) -> None:
    assert rows[(2, 8, "W", "right")][:2] == (True, 21)
    assert rows[(2, 11, "W", "right")][0] is False


def test_a_recorded_layout_change_dates_a_restriction_mapped_later(
    rows: dict,
) -> None:
    # Not in the history, so mapped by the extract's date at the latest; the
    # layout change on 2021-01-01 is the earliest it can be dated from.
    banned, relation, known_from = rows[(3, 8, "N", "through")]
    assert (banned, relation, str(known_from)) == (True, 22, "2021-01-01")
