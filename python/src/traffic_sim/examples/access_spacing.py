"""Access and signal-spacing features (issue #34, group 6 of #25):
``expressway_ramp_km``, the road distance to the nearest expressway access
point on today's Centreline (``network_features.expressway_access``), and
``next_signal_km``, the distance up the approach's street (as for same-street
neighbours, within ``NEIGHBOUR_MAX_KM``) to the nearest signal activated
before the count date. The signals file lists only today's signals, so one
removed before 2026 is never seen.

``ramp_tables`` and ``signal_spacing_tables`` register the relations ``ramps`` and
``signal_candidates``; ``next_signal_cte`` gives the ``next_signal`` CTE.
"""

from __future__ import annotations

import duckdb
import pandas as pd

from traffic_sim.network_features import expressway_access, street_neighbours


def ramp_tables(
    con: duckdb.DuckDBPyConnection, segments: str, ends: pd.DataFrame
) -> None:
    """Register ``ramps`` on ``con``: ``expressway_ramp_km`` per network
    intersection, over the Centreline ``segments`` relation."""
    con.register("ramps", expressway_access(con, segments, ends))


def signal_spacing_tables(
    con: duckdb.DuckDBPyConnection,
    signals: str,
    ends: pd.DataFrame,
    counted: set[int],
) -> None:
    """Register ``signal_candidates`` on ``con``: the signalled
    intersections (in the ``signals`` relation) along the street from each
    ``counted`` intersection."""
    signalled = {
        row[0]
        for row in con.execute(
            f"""SELECT DISTINCT centreline_intersection_id FROM {signals}
            WHERE centreline_intersection_id IS NOT NULL"""
        ).fetchall()
    }
    con.register("signal_candidates", street_neighbours(ends, counted, signalled))


def next_signal_cte(signals: str) -> str:
    """The ``next_signal`` CTE over ``usable``, ``signal_candidates`` and the
    ``signals`` relation."""
    return f"""-- The nearest signal up the approach's street, among signals
                -- activated before the count date.
                next_signal AS (
                    SELECT k.centreline_intersection_id, k.count_date, k.approach,
                        min(c.distance_km) AS next_signal_km,
                        arg_min(s.activation_date, c.distance_km)
                            AS next_signal_activated
                    FROM (SELECT DISTINCT centreline_intersection_id, count_date,
                            approach FROM usable) AS k
                    JOIN signal_candidates AS c
                        ON c.centreline_intersection_id = k.centreline_intersection_id
                        AND c.side = k.approach
                    JOIN {signals} AS s
                        ON s.centreline_intersection_id = c.neighbour_id
                        AND s.activation_date < k.count_date
                    GROUP BY ALL
                )"""
