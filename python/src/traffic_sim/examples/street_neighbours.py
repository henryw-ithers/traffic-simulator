"""Same-street neighbour features (issue #20): ``street_neighbour_volume`` and
``street_neighbour_km``, and their ``refit_`` columns (issue #28). The other
legs' neighbours (issue #57): ``<leg>_neighbour_volume`` and ``_km`` for the
``OTHER_LEGS``, each the ``street_neighbour_*`` of the intersection's leg in
that position from the approach, with the same sources and ``refit_`` columns.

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

from traffic_sim.compass import TURN_STEPS, exit_side_sql, stepped_side_sql
from traffic_sim.network_features import street_neighbours

OTHER_LEGS = {"far_side": "through", "left": "left", "right": "right"}
"""Each other leg's name, by the movement from the approach that leaves on it."""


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


def other_leg_columns() -> str:
    """The ``SELECT`` entries of the other legs' neighbours: per leg, the
    features (volume, km), their sources (id, count date) and ``refit_`` copies."""
    columns = []
    for prefix, cte in (("", "n"), ("refit_", "rn")):
        for leg in OTHER_LEGS:
            alias, name = f"{cte}_{leg}", f"{prefix}{leg}_neighbour"
            columns += [
                f"{alias}.volume AS {name}_volume",
                f"{alias}.distance_km AS {name}_km",
                f"{alias}.neighbour_id AS {name}_id",
                f"{alias}.neighbour_count_date AS {name}_count_date",
            ]
    return ",\n".join(columns)


def other_leg_joins() -> str:
    """``LEFT JOIN``s of ``neighbour`` and ``refit_neighbour`` on each other leg
    of the example ``h``'s intersection, for ``other_leg_columns``."""
    joins = []
    for cte, short in (("neighbour", "n"), ("refit_neighbour", "rn")):
        for leg, movement in OTHER_LEGS.items():
            side = stepped_side_sql("h.approach", str(TURN_STEPS[movement]))
            alias = f"{short}_{leg}"
            joins.append(f"""LEFT JOIN {cte} AS {alias}
                    ON {alias}.centreline_intersection_id = h.centreline_intersection_id
                    AND {alias}.count_date = h.count_date
                    AND {alias}.hour = hour(h.hour_start)
                    AND {alias}.approach = {side}""")
    return "\n".join(joins)
