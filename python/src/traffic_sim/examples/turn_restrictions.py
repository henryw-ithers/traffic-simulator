"""Turn-restriction features (issue #30, group 2 of #25): ``turn_banned``,
its slip lane and divided road flags and ``right_on_red_banned``, from today's
OpenStreetMap turn restrictions, each unknown before the date it is known from
(``traffic_sim.turn_restrictions``).

``turn_restriction_tables`` creates the restriction temp tables;
``TURN_RESTRICTION_CTES`` gives the ``turn``, ``turn_dated``, ``on_red`` and
``on_red_dated`` CTEs over them and ``usable``; ``all_day_bans`` lists the
bans the turn graph removes.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from traffic_sim.layout_history import LayoutEvent
from traffic_sim.turn_restrictions import (
    RIGHT_ON_RED,
    TURN_BANNED,
    restriction_tables,
)

TURN_RESTRICTION_CTES = f"""{TURN_BANNED},
                {RIGHT_ON_RED}"""


def turn_restriction_tables(
    con: duckdb.DuckDBPyConnection, staged_dir: Path, events: list[LayoutEvent]
) -> None:
    """Create the restriction temp tables on ``con`` from ``staged_dir``,
    dated with the layout history ``events``."""
    restriction_tables(con, staged_dir, events)


def all_day_bans(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Each all-day ban's ``centreline_intersection_id``, ``approach``,
    ``movement`` and ``known_from``."""
    return con.sql("""SELECT DISTINCT centreline_intersection_id, approach, movement,
            known_from FROM restricted_movements WHERE rule IS NULL""").df()
