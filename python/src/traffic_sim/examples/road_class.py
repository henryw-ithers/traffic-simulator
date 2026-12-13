"""Intersection features (issue #14): the biggest and smallest road meeting
there, the leg count, ``road_class_group`` and ``is_signalized``.

``road_class_ctes`` gives the ``legs`` and ``by_intersection`` CTEs, one row
per Centreline intersection.
"""

from __future__ import annotations

from traffic_sim.marts import FULL_TRAFFIC_SIGNAL, ROAD_CLASS_CODES

ROAD_CLASS_GROUP = """CASE
    WHEN r.highest_road_class_code < 201400 THEN 'arterial'
    WHEN r.highest_road_class_code < 201500 THEN 'collector'
    ELSE 'local' END"""
"""``road_class_group``, from the biggest road at the intersection: ``arterial``
if an expressway or arterial (or a ramp to one) meets there, else ``collector``
if a collector does, else ``local`` (local streets, laneways and the like)."""

SIGNALIZED = f"s.signal_system IS NOT NULL AND {FULL_TRAFFIC_SIGNAL}"
"""``is_signalized`` (D6 on #13): the intersection has a full traffic signal on a
signal system. False, not null, where there's no signal."""


def road_class_ctes(segments: str) -> str:
    """The ``legs`` and ``by_intersection`` CTEs over the Centreline
    ``segments`` relation."""
    return f"""legs AS (
                    SELECT unnest([from_intersection_id, to_intersection_id])
                            AS centreline_intersection_id,
                        road_class, road_class_code
                    FROM {segments}
                    WHERE {ROAD_CLASS_CODES}
                ),
                -- Roads ranked by Centreline code (lower is bigger: Expressway
                -- 201100, Major Arterial 201200, ..., Local 201500). The biggest
                -- and smallest road meeting there, plus how many legs, describe
                -- an intersection in three columns whatever its leg count.
                by_intersection AS (
                    SELECT centreline_intersection_id,
                        arg_min(road_class, road_class_code) AS highest_road_class,
                        arg_max(road_class, road_class_code) AS lowest_road_class,
                        min(road_class_code) AS highest_road_class_code,
                        CAST(count(*) AS INTEGER) AS leg_count
                    FROM legs
                    GROUP BY centreline_intersection_id
                )"""
