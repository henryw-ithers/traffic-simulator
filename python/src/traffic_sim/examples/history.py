"""Count-history features (issues #14 and #20): ``years_since_last_count``,
``last_volume`` and ``years_since_last_volume``.

``previous_count_ctes`` gives the ``count_dates`` and ``previous`` CTEs (each
count's intersection and its previous count date, which the area trend reads
too); ``last_volume_cte`` the ``last`` CTE. None of them is history at the
split's location test intersections (``has_history``).
"""

from __future__ import annotations


def has_history(never_counted: set[int], split_given: bool) -> str:
    """A SQL condition on ``k.centreline_intersection_id``: true where the
    intersection may have history, false at ``never_counted`` (the location
    test intersections) and everywhere without a split file."""
    return (
        f"k.centreline_intersection_id NOT IN ({', '.join(map(str, never_counted))})"
        if never_counted
        else str(split_given)
    )


def previous_count_ctes(hourly: str) -> str:
    """The ``count_dates`` and ``previous`` CTEs over the ``hourly`` relation."""
    return f"""-- Every count at the intersection, kept as an example or not:
                -- the City counted there either way.
                count_dates AS (
                    SELECT DISTINCT centreline_intersection_id, count_date
                    FROM {hourly}
                    WHERE centreline_intersection_id IS NOT NULL
                ),
                previous AS (
                    SELECT a.centreline_intersection_id, a.count_date,
                        max(b.count_date) AS previous_count_date
                    FROM count_dates AS a
                    JOIN count_dates AS b
                        ON b.centreline_intersection_id = a.centreline_intersection_id
                        AND b.count_date < a.count_date
                    GROUP BY ALL
                )"""


def last_volume_cte(hourly: str, history: str) -> str:
    """The ``last`` CTE over ``usable`` and the ``hourly`` relation, where
    the ``has_history`` condition ``history`` holds."""
    return f"""-- The same movement and hour at this intersection on its latest
                -- earlier count in the same Layout Period, not during
                -- construction; none at the split's location test intersections.
                last AS (
                    SELECT k.*, f.volume AS last_volume,
                        f.count_date AS last_volume_count_date,
                        date_diff('day', f.count_date, k.count_date) / 365.25
                            AS years_since_last_volume
                    FROM (SELECT DISTINCT centreline_intersection_id, count_date,
                            hour_start::TIME AS clock, approach, movement,
                            layout_period
                        FROM usable) AS k
                    JOIN {hourly} AS f
                        ON f.centreline_intersection_id = k.centreline_intersection_id
                        AND f.hour_start::TIME = k.clock
                        AND f.approach = k.approach AND f.movement = k.movement
                        AND f.is_full_hour AND f.count_date < k.count_date
                        AND f.layout_period IS NOT DISTINCT FROM k.layout_period
                        AND NOT coalesce(f.during_construction, false)
                    WHERE {history}
                    QUALIFY row_number() OVER (
                        PARTITION BY k.centreline_intersection_id, k.count_date,
                            k.clock, k.approach, k.movement
                        ORDER BY f.count_date DESC, f.count_id DESC) = 1
                )"""
