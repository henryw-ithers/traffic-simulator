"""Growth features (issue #33, group 5 of #25): ``area_trend``,
``growth_adjusted_last_volume`` and ``recent_area_trend``.

Point in time. A neighbour's change is its count volume over an earlier
count's, summed over the (hour, approach, movement) cells both counted, full
hours outside construction; neighbours are counted intersections within 2 km
by road (``network_features.road_neighbours``), never held out and never
validation intersections. With at least 3 neighbours, the median change:

- ``area_trend``: from each neighbour's latest count before D, back to its count
  nearest this intersection's last count before D and within a year of it.
  ``growth_adjusted_last_volume`` is ``last_volume`` times it. Both are history,
  null where the last volume is (location test intersections).
- ``recent_area_trend``: from the same latest count back to the neighbour's
  count before it, so never-counted intersections have it too.

``area_trend_tables`` registers the relation ``nearby``; ``area_trend_ctes``
gives the ``cells`` to ``trend`` CTEs, which read ``usable`` and ``previous``
(``history``).
"""

from __future__ import annotations

import duckdb
import pandas as pd

from traffic_sim.network_features import road_neighbours


def area_trend_tables(
    con: duckdb.DuckDBPyConnection,
    ends: pd.DataFrame,
    counted: set[int],
    allowed: set[int],
) -> None:
    """Register ``nearby`` on ``con``: the ``allowed`` neighbours by road of
    each ``counted`` intersection."""
    con.register("nearby", road_neighbours(ends, counted, allowed))


def area_trend_ctes(hourly: str, history: str) -> str:
    """The ``cells``, ``change``, ``latest``, ``since_last``, ``recent``,
    ``recent_trend`` and ``trend`` CTEs over the ``hourly`` relation;
    ``since_last`` only where the ``history.has_history`` condition
    ``history`` holds."""
    return f"""-- Issue #33. Each count's cells (hour, approach, movement), and
                -- for each pair of counts at one intersection the later's
                -- volume over the earlier's in the cells both counted.
                cells AS (
                    SELECT centreline_intersection_id AS id, count_date,
                        hour_start::TIME AS clock, approach, movement,
                        avg(volume) AS volume
                    FROM {hourly}
                    WHERE is_full_hour AND NOT coalesce(during_construction, false)
                        AND centreline_intersection_id IN
                            (SELECT neighbour_id FROM nearby)
                    GROUP BY ALL
                ),
                change AS (
                    SELECT e.id, e.count_date AS earlier_date,
                        l.count_date AS later_date,
                        sum(l.volume) / sum(e.volume) AS ratio
                    FROM cells AS e JOIN cells AS l
                        ON l.id = e.id AND l.count_date > e.count_date
                        AND l.clock = e.clock AND l.approach = e.approach
                        AND l.movement = e.movement
                    GROUP BY ALL HAVING sum(e.volume) > 0
                ),
                -- Each neighbour's latest count dated before the example.
                latest AS (
                    SELECT k.centreline_intersection_id, k.count_date,
                        n.neighbour_id, max(d.count_date) AS later_date
                    FROM (SELECT DISTINCT centreline_intersection_id, count_date
                        FROM usable) AS k
                    JOIN nearby AS n
                        ON n.centreline_intersection_id = k.centreline_intersection_id
                    JOIN (SELECT DISTINCT id, count_date FROM cells) AS d
                        ON d.id = n.neighbour_id AND d.count_date < k.count_date
                    GROUP BY ALL
                ),
                -- Its change since its count nearest this intersection's last
                -- count, within a year of it.
                since_last AS (
                    SELECT k.*, c.ratio
                    FROM latest AS k
                    JOIN previous AS p
                        ON p.centreline_intersection_id = k.centreline_intersection_id
                        AND p.count_date = k.count_date
                    JOIN change AS c
                        ON c.id = k.neighbour_id AND c.later_date = k.later_date
                        AND abs(date_diff('day', c.earlier_date,
                            p.previous_count_date)) <= 365
                    WHERE {history}
                    QUALIFY row_number() OVER (
                        PARTITION BY k.centreline_intersection_id, k.count_date,
                            k.neighbour_id
                        ORDER BY abs(date_diff('day', c.earlier_date,
                            p.previous_count_date)), c.earlier_date) = 1
                ),
                -- History-free, so never-counted intersections have it too:
                -- the neighbour's change since its count before that one.
                recent AS (
                    SELECT k.*, c.ratio
                    FROM latest AS k
                    JOIN change AS c
                        ON c.id = k.neighbour_id AND c.later_date = k.later_date
                    QUALIFY row_number() OVER (
                        PARTITION BY k.centreline_intersection_id, k.count_date,
                            k.neighbour_id
                        ORDER BY c.earlier_date DESC) = 1
                ),
                recent_trend AS (
                    SELECT centreline_intersection_id, count_date,
                        median(ratio) AS recent_area_trend,
                        max(later_date) AS recent_area_trend_source_date,
                        list(neighbour_id ORDER BY neighbour_id)
                            AS recent_area_trend_neighbour_ids
                    FROM recent GROUP BY ALL HAVING count(*) >= 3
                ),
                trend AS (
                    SELECT centreline_intersection_id, count_date,
                        median(ratio) AS area_trend,
                        max(later_date) AS area_trend_source_date,
                        list(neighbour_id ORDER BY neighbour_id)
                            AS area_trend_neighbour_ids
                    FROM since_last GROUP BY ALL HAVING count(*) >= 3
                )"""
