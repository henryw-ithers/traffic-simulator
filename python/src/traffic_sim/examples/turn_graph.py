"""Turn graph features (issue #32, group 4 of #25): ``onward_route_km``,
``movement_betweenness`` and ``movement_betweenness_time``, from the graph of
the restrictions known before the count date (``traffic_sim.turn_graph``).

``turn_graph_tables`` registers the relation ``turns``, one row per counted
intersection, approach, movement and graph, with the count dates each graph
serves (``after`` to ``until``).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import duckdb
import pandas as pd

from traffic_sim.network_features import Continuation, pair_ends
from traffic_sim.turn_graph import TurnGraph, segment_speeds, turn_graph_features


def turn_graph_tables(
    con: duckdb.DuckDBPyConnection,
    t: dict[str, str],
    ends: pd.DataFrame,
    continuations: Sequence[Continuation],
    bans: pd.DataFrame,
    counted: set[int],
    last: date,
) -> None:
    """Register ``turns`` on ``con`` for the ``counted`` intersections.
    ``t`` names the ``segments``, ``segment_ways`` and ``ways`` relations;
    ``bans`` are the all-day bans (``turn_restrictions.all_day_bans``);
    ``last`` is the latest count date."""
    speeds = segment_speeds(con, t)
    graph = TurnGraph(
        ends,
        pair_ends(ends, continuations)[0],
        dict(zip(speeds.segment, speeds.speed_kmh, strict=True)),
    )
    con.register("turns", turn_graph_features(graph, ends, bans, counted, last))
