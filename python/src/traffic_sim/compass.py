"""Compass sides: the N, E, S or W side of an intersection a road leaves on, the
leg taken for each side, and the side a turning movement leaves on.

A TMC names an approach by its compass side, so the examples' features find
legs by side too. Bearings are degrees clockwise from north. The SQL helpers
are generated from the same ``SIDES`` and ``TURN_STEPS`` as the Python ones.

The Python ``side`` rounds half to even and the SQL ``side_sql`` rounds half
away from zero, so a bearing of exactly 45, 135, 225 or 315 degrees can get a
different side from each. Both are kept as they were built.
"""

from __future__ import annotations

from collections.abc import Sequence

SIDES = "NESW"
TURN_STEPS = {"left": 1, "through": 2, "right": 3}
"""Steps clockwise round ``SIDES`` from a movement's approach side to its exit
side: through goes straight across, a left turn one step clockwise (a
southbound car from the N approach turning left heads east), a right turn one
step anticlockwise."""
STEP_MOVEMENTS = {steps: movement for movement, steps in TURN_STEPS.items()}
SIDE_NAMES = {"N": "North", "E": "East", "S": "South", "W": "West"}


def side(bearing: float) -> str:
    """The compass side, N, E, S or W, a road leaving at ``bearing`` is on."""
    return SIDES[round(bearing / 90) % 4]


def off_axis(bearing: float) -> float:
    """Degrees between ``bearing`` and its side's compass axis (0 to 45)."""
    return abs((bearing + 45) % 90 - 45)


def leg_per_side(bearings: Sequence[float]) -> dict[str, int]:
    """The index of each side's leg: when two legs are on one side, the one
    nearer the side's compass axis (the first, on a tie)."""
    best: dict[str, tuple[float, int]] = {}
    for i, bearing in enumerate(bearings):
        here, distance = side(bearing), off_axis(bearing)
        if here not in best or distance < best[here][0]:
            best[here] = (distance, i)
    return {leg_side: i for leg_side, (_, i) in best.items()}


def exit_side(approach: str, steps: int) -> str:
    """The side a movement from ``approach`` leaves on, ``steps`` clockwise
    (``TURN_STEPS``)."""
    return SIDES[(SIDES.index(approach) + steps) % 4]


def turn_steps(approach: str, exit: str) -> int:
    """The inverse of ``exit_side``: steps clockwise from ``approach`` to
    ``exit``, 0 to 3 (0 is a U-turn)."""
    return (SIDES.index(exit) - SIDES.index(approach)) % 4


def side_sql(bearing: str) -> str:
    """SQL for ``side`` of the bearing expression ``bearing``."""
    return f"'{SIDES}'[CAST(round({bearing} / 90) AS INTEGER) % 4 + 1]"


def stepped_side_sql(approach: str, steps: str) -> str:
    """SQL for ``exit_side`` of the ``approach`` column and the SQL ``steps``."""
    return f"'{SIDES}'[(instr('{SIDES}', {approach}) - 1 + {steps}) % 4 + 1]"


def exit_side_sql(approach: str = "approach", movement: str = "movement") -> str:
    """SQL for ``exit_side`` of the ``approach`` and ``movement`` columns; null
    for a movement not in ``TURN_STEPS``."""
    steps = " ".join(f"WHEN '{m}' THEN {n}" for m, n in TURN_STEPS.items())
    return stepped_side_sql(approach, f"CASE {movement} {steps} END")
