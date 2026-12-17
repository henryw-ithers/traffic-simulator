"""TTC frequency (issue #46): ``ttc_surface_trips``, the scheduled bus and
streetcar trips stopping within 100 m of the intersection in the count's hour,
on its service day type, from ``marts/ttc_trips.parquet``.

A count uses the newest timetable dated on or before it (``ttc_timetable_date``,
for the leak audit) if that is under a year old; otherwise, and from 2021 to
2023, it is blank. A timetable with no trips near is 0.

``ttc_frequency_cte`` gives the ``ttc_frequency`` CTE, one row per
intersection, count date and clock hour in ``usable``. It reads the
``holidays`` table that ``calendar.calendar_tables`` registers.
"""

from __future__ import annotations

BLANK_YEARS = (2021, 2023)
"""No timetable is fetched for 2021 to 2023 (Transitland needs an API key;
spec #40 user story 29), so counts then stay blank even when the October 2020
timetable is under a year old."""

DAY_TYPE = """CASE
    WHEN k.count_date IN (SELECT day FROM holidays) OR isodow(k.count_date) = 7
        THEN 'sunday'
    WHEN isodow(k.count_date) = 6 THEN 'saturday'
    ELSE 'weekday' END"""
"""A count's service day type: holidays run Sunday service."""


def ttc_frequency_cte(timetables: str, trips: str) -> str:
    """The ``ttc_frequency`` CTE over ``usable`` and the ``timetables`` and
    ``trips`` relations."""
    first, last = BLANK_YEARS
    return f"""ttc_frequency AS (
                    SELECT k.centreline_intersection_id, k.count_date, k.hour,
                        tt.timetable_date AS ttc_timetable_date,
                        CASE WHEN {DAY_TYPE} = 'weekday'
                                AND tt.weekday_sample IS NOT NULL
                            OR {DAY_TYPE} = 'saturday'
                                AND tt.saturday_sample IS NOT NULL
                            OR {DAY_TYPE} = 'sunday'
                                AND tt.sunday_sample IS NOT NULL
                            THEN coalesce(t.trips, 0) END AS ttc_surface_trips
                    FROM (SELECT DISTINCT centreline_intersection_id, count_date,
                            CAST(hour(hour_start) AS INTEGER) AS hour
                        FROM usable) AS k
                    LEFT JOIN {timetables} AS tt
                        ON tt.timetable_date = (
                            SELECT max(timetable_date) FROM {timetables}
                            WHERE timetable_date <= k.count_date)
                        AND k.count_date < tt.timetable_date + INTERVAL 1 YEAR
                        AND year(k.count_date) NOT BETWEEN {first} AND {last}
                    LEFT JOIN {trips} AS t
                        ON t.timetable_date = tt.timetable_date
                        AND t.centreline_intersection_id = k.centreline_intersection_id
                        AND t.day_type = {DAY_TYPE} AND t.hour = k.hour
                )"""
