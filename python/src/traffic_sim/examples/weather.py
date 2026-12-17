"""Weather features (issue #48, part 2b of #40): ``temperature_c``,
``rain_or_snow_falling``, ``rain_mm`` and ``snow_on_ground_cm``, citywide for
the count's hour, from ``marts/weather_hourly.parquet`` (``traffic_sim.weather``).

``weather_cte`` gives the ``weather`` CTE, one row per Toronto clock hour.
"""

from __future__ import annotations

from datetime import date

from traffic_sim.staging import sql_string

WEATHER = "marts/weather_hourly.parquet"  # optional: absent until fetched
RAIN_FROM = date(2013, 12, 1)
"""Toronto City's hourly precipitation starts in December 2013; ``rain_mm`` is
blank before."""


def weather_cte(weather: str | None) -> str:
    """The ``weather`` CTE from the ``weather`` relation, or with no rows
    (every column blank) when there is none."""
    if weather is None:
        return """weather AS (
                    SELECT NULL::TIMESTAMP AS hour_start,
                        NULL::DOUBLE AS temperature_c,
                        NULL::BOOLEAN AS rain_or_snow_falling,
                        NULL::DOUBLE AS rain_mm,
                        NULL::DOUBLE AS snow_on_ground_cm
                    WHERE false
                )"""
    return f"""weather AS (
                    SELECT hour_start, temperature_c, rain_or_snow_falling,
                        CASE WHEN hour_start >= DATE {sql_string(RAIN_FROM)}
                            THEN rain_mm END AS rain_mm,
                        snow_on_ground_cm
                    FROM {weather}
                )"""
