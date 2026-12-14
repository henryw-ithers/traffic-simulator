"""Rapid-transit feature (issue #20): ``rapid_transit_km``, the straight-line
distance to the nearest rapid-transit station open on the count date.

``transit_cte`` gives the ``transit`` CTE, one row per intersection and count
date in ``usable``.
"""

from __future__ import annotations

from traffic_sim.marts import projected


def transit_cte(intersections: str, stations: str) -> str:
    """The ``transit`` CTE over ``usable`` and the ``intersections`` and
    ``stations`` relations."""
    return f"""transit AS (
                    SELECT k.centreline_intersection_id, k.count_date,
                        min(ST_Distance({projected("i.location")},
                            {projected("ST_Point(s.longitude, s.latitude)")})) / 1000
                            AS rapid_transit_km
                    FROM (SELECT DISTINCT centreline_intersection_id, count_date
                        FROM usable) AS k
                    JOIN {intersections} AS i
                        ON i.centreline_intersection_id = k.centreline_intersection_id
                    JOIN {stations} AS s
                        ON coalesce(s.opened <= k.count_date, true)
                        AND coalesce(s.closed > k.count_date, true)
                    GROUP BY ALL
                )"""
