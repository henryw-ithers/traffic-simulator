"""Issue #20's features at the examples seam: build a fixture, run ``examples``,
read its output.

The fixture network (north is up; about 222 m between rows, 161 m from a
column to the next street over)::

                    N5
                    |  Other Ave
    W -- Cross Rd -- N3 - N4 -- Cross Rd -- E     (N3 to N4 is a 48 m jog)
          Long St   |
                    N2 -- Side St -- S2
          Long St   |
                    N1

Long St jogs east along Cross Rd into Other Ave. Counts at N2 (2019 and 2022)
are the examples under test; N1 (2019, 2021, 2023) and N3 (2018, 2020) are its
neighbours up and down Long St.

Apart from it, Main St runs straight north through M1, where Fork Rd leaves
50 degrees off straight to F (150 m): Fork Rd merges into Main St's stroke.
"""

import json
from pathlib import Path

import duckdb
import pytest
import yaml

from centreline_fixtures import intersection_row, segment_row, write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_signals import STUDY_AREA, signal_row, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import tmc_row, write_tmc
from traffic_sim.examples import CONTINUATIONS_FILE, examples
from traffic_sim.network_features import load_continuations
from traffic_sim.pipeline import build
from traffic_sim.raw import BuildError

X0, Y0 = -79.37, 43.65
NODES = {
    "1001": (X0, Y0),  # N1
    "1002": (X0, Y0 + 0.002),  # N2
    "1003": (X0, Y0 + 0.004),  # N3
    "1004": (X0 + 0.0006, Y0 + 0.004),  # N4
    "1005": (X0 + 0.0006, Y0 + 0.006),  # N5
    "1006": (X0 - 0.002, Y0 + 0.004),  # W
    "1007": (X0 + 0.0026, Y0 + 0.004),  # E
    "1008": (X0 + 0.0012, Y0 + 0.002),  # S2
    "2001": (X0 + 0.02, Y0),  # Main St south end
    "2002": (X0 + 0.02, Y0 + 0.002),  # M1
    "2003": (X0 + 0.02, Y0 + 0.004),  # Main St north end
    "2004": (X0 + 0.02143, Y0 + 0.00113),  # F, bearing 130 from M1
}
N1, N2, N3, F = 1001, 1002, 1003, 2004


def road(
    segment_id: str, name: str, a: str, b: str, code: str, desc: str, oneway=""
) -> dict:
    return segment_row(segment_id, name, a, b, oneway, "", code, desc,
                       [list(NODES[a]), list(NODES[b])])  # fmt: skip


SEGMENTS = [
    road("11", "Long St", "1001", "1002", "201300", "Minor Arterial"),
    road("12", "Long St", "1002", "1003", "201300", "Minor Arterial"),
    road("13", "Cross Rd", "1006", "1003", "201400", "Collector"),
    road("14", "Cross Rd", "1003", "1004", "201400", "Collector"),
    # One-way against its digitized direction: westbound, E to N4.
    road("15", "Cross Rd", "1004", "1007", "201400", "Collector", "-1"),
    road("16", "Other Ave", "1004", "1005", "201300", "Minor Arterial"),
    # One-way along its digitized direction: eastbound, away from N2.
    road("17", "Side St", "1002", "1008", "201500", "Local", "1"),
    road("21", "Main St", "2001", "2002", "201300", "Minor Arterial"),
    road("22", "Main St", "2002", "2003", "201300", "Minor Arterial"),
    road("23", "Fork Rd", "2002", "2004", "201400", "Collector"),
]
INTERSECTIONS = [
    intersection_row(cid, f"{cid}1", f"Node {cid}", "MJRSL", "", "1", "", lon, lat)
    for cid, (lon, lat) in NODES.items()
]


def count(count_id: str, day: str, cid: int) -> dict:
    lon, lat = NODES[str(cid)]
    return {"count_id": count_id, "count_date": day, "location_name": count_id,
            "longitude": str(lon), "latitude": str(lat), "centreline_type": "2",
            "centreline_id": str(cid), "px": ""}  # fmt: skip


def hour(c: dict, **volumes: int) -> list[dict]:
    """08:00 to 09:00, each named volume in every 15-minute bin."""
    bins = [("08:00", "08:15"), ("08:15", "08:30"), ("08:30", "08:45"),
            ("08:45", "09:00")]  # fmt: skip
    return [tmc_row(c, start, end, **volumes) for start, end in bins]


# N1's northbound departures towards N2: its south approach going straight on.
ROWS = [
    *hour(count("1", "2019-05-07", N2), n_appr_cars_t=10),
    *hour(count("2", "2022-05-03", N2), n_appr_cars_t=10),
    *hour(count("3", "2019-05-01", N1), s_appr_cars_t=7),  # 28 an hour
    *hour(count("4", "2021-05-04", N1), s_appr_cars_t=10),  # 40
    *hour(count("5", "2023-05-02", N1), s_appr_cars_t=20),  # 80, after both
    # N3's southbound departures towards N2: its north approach straight on.
    *hour(count("6", "2018-05-01", N3), n_appr_cars_t=5),  # 20
    *hour(count("7", "2020-05-05", N3), n_appr_cars_t=5),
    *hour(count("8", "2019-05-07", F), n_appr_cars_t=1),
    # E has a layout change between its counts; W, the control, doesn't.
    *hour(count("10", "2019-05-07", 1007), n_appr_cars_t=3),
    *hour(count("11", "2023-05-02", 1007), n_appr_cars_t=3),
    *hour(count("12", "2019-05-07", 1006), n_appr_cars_t=3),
    *hour(count("13", "2023-05-02", 1006), n_appr_cars_t=3),
]
LAYOUT_CHANGE = [{
    "id": "e-rebuild", "kind": "layout_change", "centreline_intersection_ids": [1007],
    "start": "2021-06-01", "description": "Rebuilt.",
    "sources": [{"url": "https://www.toronto.ca/example", "accessed": "2026-12-06"}],
}]  # fmt: skip

# Station C (about 56 m north of N2) closed before 2020; B (about 111 m) opened
# in 2021; A (about 5 km) has always been open.
STOPS = [
    ("1", "A Station - Northbound Platform", X0, Y0 + 0.047),
    ("1", "B Station - Northbound Platform", X0, Y0 + 0.003),
]
STATION_DATES = f"""line,station,opened,closed,longitude,latitude,source
1,B,2021-01-01,,,,fixture
3,C,1985-03-24,2020-01-01,{X0},{Y0 + 0.0025},fixture
"""


def split_file(
    path: Path,
    location_test_ids: list[int],
    validation_ids: list[int],
    confirmation_ids: list[int] | None = None,
) -> Path:
    confirmation = {"confirmation": {"seed": 2, "share": 0.1,
        "drawn": "2026-12-08", "ids": confirmation_ids}}  # fmt: skip
    path.write_text(yaml.safe_dump({
        "seed": 1, "location_share": 0.25, "cut_off": "2025-01-01",
        "validation_share": 0.1, "validation_cut_off": "2024-01-01",
        "drawn": "2026-12-05", "provenance": [],
        "location_test_ids": location_test_ids, "validation_ids": validation_ids,
        **(confirmation if confirmation_ids else {}),
    }))  # fmt: skip
    return path


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build once; run examples with N3 in the location test set (``n3_test``),
    in validation (``n3_validation``), in the Confirmation Set
    (``n3_confirmation``) and in none (``n3_free``)."""
    tmp_path = tmp_path_factory.mktemp("network")
    study_area = tmp_path / "study_area.geojson"
    study_area.write_text(json.dumps(STUDY_AREA))
    data_dir, raw_dir = tmp_path / "data", tmp_path / "data" / "raw"
    write_signals(raw_dir, [signal_row("0002", X0, Y0, "TransSuite", "SA1",
                                       node_id="1002")])  # fmt: skip
    write_centreline(raw_dir, segments=SEGMENTS, intersections=INTERSECTIONS)
    write_tmc(raw_dir, "tmc_raw_data_2010_2019.csv", "2026-11-21", ROWS)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir, STOPS)
    history = tmp_path / "layout_history.yaml"
    history.write_text(yaml.safe_dump(LAYOUT_CHANGE))
    station_dates = tmp_path / "station_dates.csv"
    station_dates.write_text(STATION_DATES)
    build(
        raw_dir,
        data_dir,
        study_area=study_area,
        layout_history=history,
        station_dates=station_dates,
    )
    runs = [
        ("n3_test", [N3], [], []),
        ("n3_validation", [], [N3], []),
        ("n3_confirmation", [], [], [N3]),
        ("n3_free", [], [], []),
    ]
    for name, test_ids, validation_ids, confirmation_ids in runs:
        split = split_file(
            tmp_path / f"{name}.yaml", test_ids, validation_ids, confirmation_ids
        )
        examples(data_dir, tmp_path / name, split)
    # Fork Rd forced to carry on as Main St (north) at M1.
    forced = tmp_path / "continuations.yaml"
    forced.write_text(yaml.safe_dump([{
        "from_street": "Fork Rd", "to_street": "Main St",
        "centreline_intersection_id": 2002, "source": "fixture",
    }]))  # fmt: skip
    split = split_file(tmp_path / "forced.yaml", [N3], [])
    examples(data_dir, tmp_path / "forced", split, forced)
    return tmp_path


def feature(made: Path, run: str, count_id: int, approach: str, column: str):
    [(value,)] = duckdb.connect().execute(f"""
        SELECT DISTINCT {column} FROM '{made / run / "examples.parquet"}'
        WHERE count_id = {count_id} AND approach = '{approach}'
            AND movement = 'through'
        """).fetchall()
    return value


def test_neighbour_volume_is_the_latest_earlier_count_up_the_street(
    made: Path,
) -> None:
    # Approach S at N2 is fed by N1's northbound departures.
    assert feature(made, "n3_test", 1, "S", "street_neighbour_volume") == 28
    # 2022: the 2021 count, not 2019's, and never 2023's.
    assert feature(made, "n3_test", 2, "S", "street_neighbour_volume") == 40
    # Its source, recorded for the leak audit.
    assert feature(made, "n3_test", 2, "S", "street_neighbour_id") == N1
    assert str(feature(made, "n3_test", 2, "S", "street_neighbour_count_date")) == (
        "2021-05-04"
    )
    km = feature(made, "n3_test", 2, "S", "street_neighbour_km")
    assert 0.21 < km < 0.23
    # N1 itself: no earlier count at N2 sends anything back down Long St
    # (N2's counts are later or have no southbound departures that hour).
    assert feature(made, "n3_test", 3, "N", "street_neighbour_volume") is None


def test_neighbour_never_reads_a_held_out_or_confirmation_intersection(
    made: Path,
) -> None:
    assert feature(made, "n3_free", 2, "N", "street_neighbour_volume") == 20
    assert feature(made, "n3_test", 2, "N", "street_neighbour_volume") is None
    assert feature(made, "n3_validation", 2, "N", "street_neighbour_volume") is None
    assert feature(made, "n3_confirmation", 2, "N", "street_neighbour_volume") is None


def test_refit_neighbour_may_read_a_validation_intersection_but_no_location_test(
    made: Path,
) -> None:
    # The refit and test predictions learn from validation's counts (#28).
    assert feature(made, "n3_validation", 2, "N", "refit_street_neighbour_volume") == 20
    assert feature(made, "n3_validation", 2, "N", "refit_street_neighbour_id") == N3
    km = feature(made, "n3_validation", 2, "N", "refit_street_neighbour_km")
    assert 0.21 < km < 0.23
    assert (
        str(feature(made, "n3_validation", 2, "N", "refit_street_neighbour_count_date"))
        == "2020-05-05"
    )
    assert feature(made, "n3_test", 2, "N", "refit_street_neighbour_volume") is None
    # Elsewhere the two agree.
    assert feature(made, "n3_free", 2, "N", "refit_street_neighbour_volume") == 20
    assert feature(made, "n3_test", 2, "S", "refit_street_neighbour_volume") == 40


def test_each_row_sees_the_other_legs_neighbours_by_position(made: Path) -> None:
    # At N2, the S approach's far side is the N leg (fed by N3) and the N
    # approach's is the S leg (fed by N1); its left leg is W, right leg E.
    assert feature(made, "n3_free", 2, "S", "far_side_neighbour_volume") == 20
    assert feature(made, "n3_free", 2, "S", "far_side_neighbour_id") == N3
    assert feature(made, "n3_free", 2, "N", "far_side_neighbour_volume") == 40
    km = feature(made, "n3_free", 2, "N", "far_side_neighbour_km")
    assert 0.21 < km < 0.23
    assert str(feature(made, "n3_free", 2, "N", "far_side_neighbour_count_date")) == (
        "2021-05-04"
    )
    # Each is the leg's own street_neighbour_*, moved onto this row.
    assert feature(made, "n3_free", 2, "N", "left_neighbour_volume") == feature(
        made, "n3_free", 2, "E", "street_neighbour_volume"
    )
    assert feature(made, "n3_free", 2, "S", "right_neighbour_volume") == feature(
        made, "n3_free", 2, "E", "street_neighbour_volume"
    )
    # Side St (E) reaches no counted intersection.
    assert feature(made, "n3_free", 2, "N", "left_neighbour_volume") is None


def test_other_legs_neighbours_follow_the_held_out_rules(made: Path) -> None:
    for run in ("n3_test", "n3_validation", "n3_confirmation"):
        assert feature(made, run, 2, "S", "far_side_neighbour_volume") is None
    # The refit's may read validation, never the location test.
    refit = "refit_far_side_neighbour_volume"
    assert feature(made, "n3_validation", 2, "S", refit) == 20
    assert feature(made, "n3_validation", 2, "S", "refit_far_side_neighbour_id") == N3
    assert feature(made, "n3_test", 2, "S", refit) is None
    assert feature(made, "n3_test", 2, "N", refit) == 40


def test_neighbours_follow_the_street_name(made: Path) -> None:
    # East of N2 is Side St, which reaches no counted intersection.
    assert feature(made, "n3_free", 2, "E", "street_neighbour_volume") is None


def test_rapid_transit_distance_uses_stations_open_on_the_count_date(
    made: Path,
) -> None:
    km_2019 = feature(made, "n3_test", 1, "S", "rapid_transit_km")
    km_2022 = feature(made, "n3_test", 2, "S", "rapid_transit_km")
    assert 0.05 < km_2019 < 0.06  # C, before it closed; B wasn't open
    assert 0.10 < km_2022 < 0.12  # B; C has closed


def test_a_through_route_continues_across_a_jog(made: Path) -> None:
    # Long St (2 x 222 m) carries on into Other Ave (222 m) across the jog.
    assert 0.65 < feature(made, "n3_test", 1, "S", "through_route_km") < 0.68
    assert 0.09 < feature(made, "n3_test", 1, "S", "crossing_route_km") < 0.1  # Side
    assert feature(made, "n3_test", 3, "S", "crossing_route_km") is None  # dead end


def test_betweenness_is_higher_through_the_network_than_at_a_dead_end(
    made: Path,
) -> None:
    assert feature(made, "n3_test", 3, "S", "betweenness") == 0
    assert feature(made, "n3_test", 6, "S", "betweenness") > 0


def test_a_road_ending_at_a_through_road_merges_into_its_stroke(made: Path) -> None:
    # Fork Rd (150 m) + Main St (2 x 222 m); a side street at 90 degrees, like
    # Side St, doesn't merge (crossing_route_km above stays its own length).
    assert 0.57 < feature(made, "n3_test", 8, "N", "through_route_km") < 0.62


def test_last_volume_is_the_latest_strictly_earlier_count(made: Path) -> None:
    # N1's south approach going straight on: 28 (2019), 40 (2021), 80 (2023).
    assert feature(made, "n3_test", 3, "S", "last_volume") is None  # its first
    assert feature(made, "n3_test", 4, "S", "last_volume") == 28
    assert feature(made, "n3_test", 5, "S", "last_volume") == 40  # not 2019's
    assert str(feature(made, "n3_test", 5, "S", "last_volume_count_date")) == (
        "2021-05-04"
    )
    years = feature(made, "n3_test", 5, "S", "years_since_last_volume")
    assert round(years, 4) == round(728 / 365.25, 4)  # 2021-05-04 to 2023-05-02


def test_last_volume_is_null_at_location_test_intersections_only(
    made: Path,
) -> None:
    assert feature(made, "n3_free", 7, "N", "last_volume") == 20  # from 2018
    assert feature(made, "n3_test", 7, "N", "last_volume") is None
    # Kept at validation intersections: training blanks it in selection only.
    assert feature(made, "n3_validation", 7, "N", "last_volume") == 20


def test_a_listed_continuation_forces_the_pair(made: Path) -> None:
    # Fork Rd (150 m) now carries on as Main St north (222 m) alone; Main St
    # south, released, merges into that stroke instead of the other way round.
    assert 0.35 < feature(made, "forced", 8, "N", "through_route_km") < 0.39


def test_a_continuation_whose_streets_dont_meet_is_refused(made: Path) -> None:
    bad = made / "bad.yaml"
    bad.write_text(yaml.safe_dump([{
        "from_street": "Fork Rd", "to_street": "Long St",
        "centreline_intersection_id": 2002, "source": "fixture",
    }]))  # fmt: skip
    with pytest.raises(BuildError, match="don't both meet"):
        examples(made / "data", made / "bad", None, bad)


def test_the_continuations_file_is_valid() -> None:
    known = load_continuations(CONTINUATIONS_FILE)
    assert {(c.from_street, c.to_street) for c in known} >= {
        ("Dupont St", "Dundas St W"),
    }


def test_last_volume_comes_only_from_the_same_layout_period(made: Path) -> None:
    assert feature(made, "n3_free", 13, "N", "last_volume") == 12  # W, 2019
    assert feature(made, "n3_free", 11, "N", "last_volume") is None  # E rebuilt


def one_way(made: Path, count_id: int, approach: str, movement: str):
    [row] = duckdb.connect().execute(f"""
        SELECT approach_one_way, exit_one_way
        FROM '{made / "n3_free" / "examples.parquet"}'
        WHERE count_id = {count_id} AND approach = '{approach}'
            AND movement = '{movement}'
        """).fetchall()
    return row


def test_one_way_says_which_way_the_approach_and_exit_legs_run(made: Path) -> None:
    # N2: Long St two-way north and south, Side St one-way eastbound to the
    # east (away from N2), nothing to the west.
    assert one_way(made, 1, "S", "through") == ("two_way", "two_way")
    assert one_way(made, 1, "S", "right") == ("two_way", "away")  # onto Side St
    assert one_way(made, 1, "S", "left") == ("two_way", None)  # no west leg
    # Into N2 from Side St would be the wrong way.
    assert one_way(made, 1, "E", "through")[0] == "away"
    # E: Cross Rd one-way westbound, away from E; drawn the other way round.
    assert one_way(made, 11, "N", "right") == (None, "away")


def test_one_way_is_never_set_before_a_layout_change(made: Path) -> None:
    # E's 2019 count came before its 2021 rebuild: today's Centreline may not
    # describe it, so no example carries a one-way value from it.
    [(rows,)] = duckdb.connect().execute(f"""
        SELECT count(*) FROM '{made / "n3_free" / "examples.parquet"}'
        WHERE count_id = 10
            AND (approach_one_way IS NOT NULL OR exit_one_way IS NOT NULL)
        """).fetchall()
    assert rows == 0
