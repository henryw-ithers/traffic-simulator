"""Same-street neighbour features (issue #20): ``street_neighbour_volume`` and
``street_neighbour_km``, and their ``refit_`` columns (issue #28).

A neighbour is a counted intersection up the approach's street within
``network_features.NEIGHBOUR_MAX_KM`` (``street_neighbours``); its volume is
what it sent back along the street towards the example on its latest count
of the same hour dated before the example. ``street_neighbour_tables``
registers the relation ``candidates``; ``street_neighbour_ctes`` gives the
``flow``, ``neighbour`` and ``refit_neighbour`` CTEs.
"""

from __future__ import annotations

import duckdb
import pandas as pd

from traffic_sim.compass import exit_side_sql
from traffic_sim.network_features import street_neighbours


def street_neighbour_tables(
    con: duckdb.DuckDBPyConnection,
    ends: pd.DataFrame,
    counted: set[int],
    allowed: set[int],
) -> None:
    """Register ``candidates`` on ``con``: the ``allowed`` neighbours along
    the street from each ``counted`` intersection."""
    con.register("candidates", street_neighbours(ends, counted, allowed))


def neighbour_cte(name: str, allowed: str) -> str:
    """A ``WITH`` entry: per example hour and approach, the nearest of the
    ``candidates`` meeting ``allowed`` with a count of that hour before the
    example, and its latest such count."""
    return f"""{name} AS (
        SELECT k.*, f.volume, c.distance_km, f.neighbour_id,
            f.count_date AS neighbour_count_date
        FROM (SELECT DISTINCT centreline_intersection_id, count_date,
                hour(hour_start) AS hour, approach FROM usable) AS k
        JOIN candidates AS c
            ON c.centreline_intersection_id = k.centreline_intersection_id
            AND c.side = k.approach AND {allowed}
        JOIN flow AS f
            ON f.neighbour_id = c.neighbour_id
            AND f.exit_side = c.neighbour_side
            AND f.hour = k.hour AND f.count_date < k.count_date
        QUALIFY row_number() OVER (
            PARTITION BY k.centreline_intersection_id, k.count_date,
                k.hour, k.approach
            ORDER BY c.distance_km, f.count_date DESC) = 1
    )"""


def street_neighbour_ctes(hourly: str, validation: str) -> str:
    """The ``flow``, ``neighbour`` and ``refit_neighbour`` CTEs over
    ``usable`` and the ``hourly`` relation. ``validation`` lists the
    validation intersections, which ``neighbour`` (selection's) skips."""
    return f"""-- Departures from each count's hours by exit side: what a
                -- neighbour sends back along the street towards an example.
                flow AS (
                    SELECT centreline_intersection_id AS neighbour_id, count_date,
                        hour(hour_start) AS hour, {exit_side_sql()} AS exit_side,
                        sum(volume) AS volume
                    FROM {hourly}
                    WHERE is_full_hour AND centreline_intersection_id IS NOT NULL
                    GROUP BY ALL
                ),
                -- The nearest neighbour up the approach's street with a count of
                -- the same hour dated before the example; its latest such count.
                -- Selection's (neighbour) skips validation intersections.
                {neighbour_cte("neighbour", f"c.neighbour_id NOT IN ({validation})"
                    if validation else "true")},
                {neighbour_cte("refit_neighbour", "true")}"""
