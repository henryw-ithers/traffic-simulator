"""Midblock counts (issue #56): ``staged/midblock_volumes.parquet``, the hourly
volume of every Speed / Volume / Classification Count, by direction.

The City publishes the raw 15-minute bins in three kinds of file (volume,
speed and vehicle class), each count in one of them; a bin's volume is its
``volume_15min``, or the sum of its speed or class columns. A row is one
count, direction, hour of the day and kind of day (weekday or weekend): the
mean over the count's full hours (four bins).

Dropped: bins without a direction; a direction's whole day with no vehicles at
all (a recorder that failed, or the empty side of a one-way street); and every
row of a count that has an hour above ``MAX_HOURLY`` in one direction, which
no Toronto surface road carries. Lake Shore Blvd W's busiest counts, at 5,315,
are real; the counts above the limit are recorder faults (Ookwemin St shows
9,472 vehicles in 15 minutes at 02:45).
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from traffic_sim.raw import MIDBLOCK, BuildError, RawFile, latest_matching
from traffic_sim.staging import (
    provenance_sql,
    read_csv_sql,
    require_columns,
    sql_string,
)

MAX_HOURLY = 5500
COLUMNS = ["count_id", "centreline_id", "time_start", "direction"]
DIRECTIONS = ("NB", "EB", "SB", "WB")


def bins_sql(con: duckdb.DuckDBPyConnection, raw: RawFile) -> str:
    """One raw file's 15-minute bins, its volume columns summed."""
    relation = read_csv_sql(raw.path)
    require_columns(con, raw, relation, COLUMNS)
    described = con.execute(f"DESCRIBE SELECT * FROM {relation}").fetchall()
    volumes = [row[0] for row in described if row[0].startswith("vol")]
    if not volumes:
        raise BuildError(f"{raw.path} ({raw.source.name}) has no volume columns")
    volume = " + ".join(f"coalesce(CAST({v} AS INTEGER), 0)" for v in volumes)
    return f"""
        SELECT CAST(count_id AS BIGINT) AS midblock_count_id,
            CAST(centreline_id AS BIGINT) AS centreline_segment_id,
            CAST(time_start AS TIMESTAMP) AS time_start, direction,
            {volume} AS volume
        FROM {relation}"""


def stage_midblock_volumes(
    con: duckdb.DuckDBPyConnection, raw_dir: Path, staged_dir: Path
) -> Path | None:
    """Write the table; skipped, returning None, when no file is downloaded."""
    if not any((Path(raw_dir) / MIDBLOCK.name).glob("*/*.csv")):
        print("no midblock counts downloaded: skipping staged/midblock_volumes")
        return None
    raw_files = latest_matching(raw_dir, MIDBLOCK)
    by_date = {raw.download_date: raw for raw in raw_files}
    bins = " UNION ALL ".join(bins_sql(con, raw) for raw in raw_files)
    out = staged_dir / "midblock_volumes.parquet"
    con.execute(f"""
        COPY (
            WITH bins AS (
                SELECT *, sum(volume) OVER (PARTITION BY midblock_count_id,
                    direction, CAST(time_start AS DATE)) AS day_volume
                FROM ({bins})
                WHERE direction IN {DIRECTIONS}
            ), hours AS (
                SELECT midblock_count_id, centreline_segment_id, direction,
                    date_trunc('hour', time_start) AS hour_start,
                    sum(volume) AS volume
                FROM bins WHERE day_volume > 0
                GROUP BY ALL HAVING count(*) = 4
            ), faulty AS (
                SELECT DISTINCT midblock_count_id FROM hours
                WHERE volume > {MAX_HOURLY}
            )
            SELECT midblock_count_id, centreline_segment_id, direction,
                isodow(hour_start) > 5 AS is_weekend,
                CAST(hour(hour_start) AS INTEGER) AS hour,
                avg(volume) AS volume, count(*) AS days,
                -- The whole count's last day: none of it is known before that.
                any_value(last_day) AS last_day,
                {provenance_sql(*by_date.values())} AS provenance
            FROM hours JOIN (
                SELECT midblock_count_id, CAST(max(time_start) AS DATE) AS last_day
                FROM bins GROUP BY ALL) USING (midblock_count_id)
            WHERE midblock_count_id NOT IN (SELECT midblock_count_id FROM faulty)
            GROUP BY ALL
            ORDER BY ALL
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    return out
