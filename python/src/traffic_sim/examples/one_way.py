"""One-way features (issue #29, group 3 of #25): ``approach_one_way`` and
``exit_one_way``, from today's Centreline (``network_features.one_way_legs``).

``one_way_tables`` registers the relation ``one_way``, one row per
intersection and side.
"""

from __future__ import annotations

import duckdb
import pandas as pd

from traffic_sim.network_features import one_way_legs


def one_way_tables(con: duckdb.DuckDBPyConnection, ends: pd.DataFrame) -> None:
    """Register ``one_way`` on ``con``."""
    con.register("one_way", one_way_legs(ends))
