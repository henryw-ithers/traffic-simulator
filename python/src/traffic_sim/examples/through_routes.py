"""Through-route features (issue #20): ``through_route_km``,
``crossing_route_km`` and ``betweenness``, from today's Centreline
(``network_features.through_routes``).

``through_route_tables`` registers the relation ``network``, one row per
network intersection.
"""

from __future__ import annotations

from collections.abc import Sequence

import duckdb
import pandas as pd

from traffic_sim.network_features import Continuation, through_routes


def through_route_tables(
    con: duckdb.DuckDBPyConnection,
    ends: pd.DataFrame,
    continuations: Sequence[Continuation],
) -> None:
    """Register ``network`` on ``con``."""
    con.register("network", through_routes(ends, continuations))
