"""``compass`` seam tests: the compass side of a bearing, the leg chosen per
side, and a movement's exit side, in Python and in the SQL generated from the
same table."""

import duckdb
import pytest

from traffic_sim.compass import (
    exit_side,
    exit_side_sql,
    leg_per_side,
    side,
    side_sql,
    turn_steps,
)


@pytest.mark.parametrize(
    "bearing, expected",
    [(0, "N"), (44, "N"), (46, "E"), (90, "E"), (180, "S"), (269, "W"), (316, "N")],
)
def test_a_bearing_is_on_the_nearest_compass_side(bearing: float, expected: str):
    assert side(bearing) == expected


def test_the_leg_nearer_the_axis_wins_a_side() -> None:
    # 10 and 350 are both N; 350 is 10 off the axis, 5 is 5 off.
    assert leg_per_side([350, 5, 95, 170]) == {"N": 1, "E": 2, "S": 3}
    assert leg_per_side([]) == {}


@pytest.mark.parametrize(
    "approach, movement, expected",
    # a southbound car from the N approach turning left heads east
    [("N", "left", "E"), ("N", "through", "S"), ("N", "right", "W"),
     ("E", "left", "S"), ("W", "right", "S"), ("S", "through", "N")],
)  # fmt: skip
def test_a_movement_leaves_on_its_exit_side(
    approach: str, movement: str, expected: str
) -> None:
    steps = {"left": 1, "through": 2, "right": 3}[movement]
    assert exit_side(approach, steps) == expected
    assert turn_steps(approach, expected) == steps


def test_a_u_turn_takes_no_steps() -> None:
    assert turn_steps("E", "E") == 0


def test_the_sql_agrees_with_python() -> None:
    rows = duckdb.sql(f"""
        SELECT approach, movement, {exit_side_sql()} AS exit_side
        FROM (VALUES ('N', 'left'), ('N', 'through'), ('N', 'right'),
            ('E', 'left'), ('W', 'right'), ('S', 'through')) AS t(approach, movement)
        """).fetchall()
    steps = {"left": 1, "through": 2, "right": 3}
    assert [r[2] for r in rows] == [exit_side(a, steps[m]) for a, m, _ in rows]
    bearings = [0.0, 44.0, 46.0, 90.0, 180.0, 269.0, 316.0]
    sides = duckdb.sql(
        f"SELECT {side_sql('b')} FROM unnest($1::DOUBLE[]) AS t(b)",
        params=[bearings],
    ).fetchall()
    assert [s for (s,) in sides] == [side(b) for b in bearings]
