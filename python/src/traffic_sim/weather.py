"""Weather from Environment and Climate Change Canada's climate data (#48).

``build_weather`` stages the latest download of every hourly and daily climate
file (``staged/climate_hourly.parquet``, ``staged/climate_daily.parquet``) and
writes ``marts/weather_hourly.parquet``: one row per Toronto clock hour, with
the citywide weather that hour.

ECCC stamps its hours in local standard time (EST, UTC-5) all year, and an
hourly row's precipitation amount is for the hour ending at its stamp. So an
hour starting at ``hour_start`` (Toronto time, daylight saving included) takes
the row that closes it, stamped ``hour_start`` + 1 hour converted to EST: its
precipitation falls inside the hour, and its temperature and weather are
observed at the hour's end.

- ``temperature_c`` and ``rain_or_snow_falling`` come from Pearson: station
  5097 before ``PEARSON_HANDOVER`` and its successor 51459 from then on. A
  Pearson row with no weather description reads as not falling (since 2013
  Pearson describes the weather every third hour, plus any hour when
  something is falling). An hour with neither a temperature nor a
  description wasn't observed, and is blank.
- ``rain_mm`` is Toronto City's (31688) hourly precipitation amount. Pearson
  has none in the hourly data. It is blank before December 2013, which the
  examples enforce (``traffic_sim.examples.weather``).
- ``snow_on_ground_cm`` is Pearson's daily snow depth on the hour's date,
  from the station of that date. A blank depth reads as 0 (Henry,
  2026-12-18), unless the day's row has no temperature or precipitation value
  either: then the station recorded nothing, and it stays blank.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import duckdb

from traffic_sim.raw import (
    CLIMATE_RECORDS,
    PEARSON,
    PEARSON_UNTIL_2013,
    TORONTO_CITY,
    BuildError,
    RawFile,
    climate_periods,
    downloads,
)
from traffic_sim.staging import sql_string

PEARSON_HANDOVER = datetime(2013, 6, 13, 14, 0)
"""The first EST hour taken from station 51459 rather than 5097: 5097's last
observation is 2013-06-13 13:00 EST (51459 starts on 2013-06-11). The daily
snow depth is 5097's up to that date, 51459's after."""

FALLING = (
    r"(^|,)\s*(Moderate |Heavy )?(Freezing (Rain|Drizzle)|Rain( Showers)?|Drizzle"
    r"|Snow( Showers)?|Snow Grains|Snow Pellets|Ice Pellets|Ice Pellet Showers"
    r"|Hail)\s*(,|$)"
)
"""A weather description with rain or snow falling: one of its comma-separated
parts names rain, drizzle, snow, ice pellets or hail. Blowing or drifting snow,
fog, haze, thunderstorms alone and sky states don't count."""

HOURLY_COLUMNS = [
    "Date/Time (LST)",
    "Temp (°C)",
    "Precip. Amount (mm)",
    "Weather",
]
OBSERVATIONS = [
    "Max Temp (°C)",
    "Min Temp (°C)",
    "Mean Temp (°C)",
    "Total Rain (mm)",
    "Total Snow (cm)",
    "Total Precip (mm)",
]
"""The daily columns that show a station was recording that day."""
DAILY_COLUMNS = ["Date/Time", "Snow on Grnd (cm)", *OBSERVATIONS]

__all__ = ["FALLING", "PEARSON_HANDOVER", "build_weather"]


def latest_climate_files(raw_dir: Path, hourly: bool) -> list[RawFile]:
    """The latest download of every hourly (or daily) climate file on disk."""
    return [
        raw
        for record in CLIMATE_RECORDS
        if record.hourly == hourly
        # Every period up to this year that has been downloaded.
        for period in climate_periods(record, date.today())
        for raw in downloads(raw_dir, record.source, period.resource)[-1:]
    ]


def provenance_of(files: list[RawFile]) -> str:
    """The distinct (dataset, download date) pairs of ``files``, as SQL."""
    pairs = sorted({(raw.source.name, raw.download_date) for raw in files})
    items = ", ".join(
        f"{{'dataset': {sql_string(name)}, 'download_date': DATE '{day}'}}"
        for name, day in pairs
    )
    return f"[{items}]"


def read_climate(
    con: duckdb.DuckDBPyConnection, files: list[RawFile], columns: list[str]
) -> str:
    """The files as one text relation with a ``station_id`` column, after
    checking every file has ``columns``."""
    paths = "[" + ", ".join(sql_string(raw.path) for raw in files) + "]"
    relation = (
        f"(SELECT CAST(regexp_extract(filename, '(hourly|daily)_(\\d+)_', 2) "
        f"AS INTEGER) AS station_id, * FROM read_csv({paths}, header = true, "
        # Hours with no observations are short rows: pad them. Without this
        # DuckDB's sniffer reads such months as one column.
        "all_varchar = true, union_by_name = true, filename = true, "
        "null_padding = true, delim = ',', quote = '\"', escape = '\"'))"
    )
    present = {row[0] for row in con.execute(f"DESCRIBE {relation}").fetchall()}
    missing = [column for column in columns if column not in present]
    if missing:
        raise BuildError(
            f"ECCC climate files under {files[0].path.parents[2]} are missing "
            f"expected column(s) {', '.join(missing)}; the layout may have changed."
        )
    return relation


def number(column: str) -> str:
    return f"TRY_CAST(nullif(trim(\"{column}\"), '') AS DOUBLE)"


def build_weather(
    con: duckdb.DuckDBPyConnection, raw_dir: Path, staged_dir: Path, marts_dir: Path
) -> Path | None:
    """Write the staged climate tables and ``marts/weather_hourly.parquet``.

    Skipped, returning None, when no hourly climate file is downloaded.
    """
    hourly = latest_climate_files(raw_dir, hourly=True)
    if not hourly:
        print("no ECCC climate files downloaded: skipping marts/weather_hourly")
        return None
    daily = latest_climate_files(raw_dir, hourly=False)
    if not daily:
        raise BuildError(
            f"hourly ECCC climate files but no daily ones under {raw_dir}; "
            "run `traffic-sim fetch` first."
        )
    staged_hourly = staged_dir / "climate_hourly.parquet"
    con.execute(f"""
        COPY (
            SELECT station_id,
                strptime("Date/Time (LST)", '%Y-%m-%d %H:%M') AS observed_lst,
                {number("Temp (°C)")} AS temperature_c,
                {number("Precip. Amount (mm)")} AS precipitation_mm,
                nullif(nullif(trim("Weather"), ''), 'NA') AS weather,
                {provenance_of(hourly)} AS provenance
            FROM {read_climate(con, hourly, HOURLY_COLUMNS)}
            ORDER BY station_id, observed_lst
        ) TO {sql_string(staged_hourly)} (FORMAT parquet)
        """)
    [(unread,)] = con.execute(
        "SELECT count(*) FILTER (observed_lst IS NULL) "
        f"FROM read_parquet({sql_string(staged_hourly)})"
    ).fetchall()
    if unread:
        raise BuildError(f"{unread} ECCC hourly rows have no readable time")
    staged_daily = staged_dir / "climate_daily.parquet"
    con.execute(f"""
        COPY (
            SELECT station_id, CAST("Date/Time" AS DATE) AS day,
                {number("Snow on Grnd (cm)")} AS snow_on_ground_cm,
                coalesce({", ".join(map(number, OBSERVATIONS))}) IS NOT NULL
                    AS other_observation,
                {provenance_of(daily)} AS provenance
            FROM {read_climate(con, daily, DAILY_COLUMNS)}
            ORDER BY station_id, day
        ) TO {sql_string(staged_daily)} (FORMAT parquet)
        """)
    [(unread,)] = con.execute(
        "SELECT count(*) FILTER (day IS NULL) "
        f"FROM read_parquet({sql_string(staged_daily)})"
    ).fetchall()
    if unread:
        raise BuildError(f"{unread} ECCC daily rows have no readable date")
    handover = sql_string(PEARSON_HANDOVER.isoformat(sep=" "))
    out = marts_dir / "weather_hourly.parquet"
    con.execute(f"""
        COPY (
            WITH observed AS (
                -- EST to Toronto time; the row closes the hour before it.
                SELECT *, timezone('America/Toronto', timezone('UTC',
                        observed_lst + INTERVAL 5 HOUR)) - INTERVAL 1 HOUR
                        AS hour_start
                FROM read_parquet({sql_string(staged_hourly)})
            ),
            pearson AS (
                SELECT hour_start, observed_lst, temperature_c,
                    -- No observation at all (a short row): unknown.
                    CASE WHEN temperature_c IS NOT NULL OR weather IS NOT NULL
                        THEN coalesce(
                            regexp_matches(weather, {sql_string(FALLING)}), false)
                        END AS rain_or_snow_falling
                FROM observed
                WHERE (station_id = {PEARSON_UNTIL_2013}
                        AND observed_lst < TIMESTAMP {handover})
                    OR (station_id = {PEARSON}
                        AND observed_lst >= TIMESTAMP {handover})
            ),
            city AS (
                SELECT hour_start, observed_lst, precipitation_mm AS rain_mm
                FROM observed WHERE station_id = {TORONTO_CITY}
            ),
            snow AS (
                SELECT day, CASE WHEN other_observation
                        THEN coalesce(snow_on_ground_cm, 0)
                        ELSE snow_on_ground_cm END AS snow_on_ground_cm
                FROM read_parquet({sql_string(staged_daily)})
                WHERE (station_id = {PEARSON_UNTIL_2013}
                        AND day <= CAST(TIMESTAMP {handover} AS DATE))
                    OR (station_id = {PEARSON}
                        AND day > CAST(TIMESTAMP {handover} AS DATE))
            ),
            hours AS (
                SELECT coalesce(p.hour_start, c.hour_start) AS hour_start,
                    coalesce(p.observed_lst, c.observed_lst) AS observed_lst,
                    p.temperature_c, p.rain_or_snow_falling, c.rain_mm
                FROM pearson AS p
                FULL JOIN city AS c ON c.observed_lst = p.observed_lst
            )
            SELECT h.hour_start, h.temperature_c, h.rain_or_snow_falling,
                h.rain_mm, s.snow_on_ground_cm,
                list_distinct(list_concat(
                    (SELECT any_value(provenance)
                        FROM read_parquet({sql_string(staged_hourly)})),
                    (SELECT any_value(provenance)
                        FROM read_parquet({sql_string(staged_daily)}))
                )) AS provenance
            FROM hours AS h
            LEFT JOIN snow AS s ON s.day = CAST(h.hour_start AS DATE)
            -- When clocks fall back, two EST hours share a Toronto hour: the
            -- earlier one is kept.
            QUALIFY row_number() OVER (
                PARTITION BY h.hour_start ORDER BY h.observed_lst) = 1
            ORDER BY h.hour_start
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    return out
