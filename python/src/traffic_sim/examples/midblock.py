"""Midblock counts near an approach (issue #56): the vehicles an hour heading
towards the intersection on the approach's street
(``midblock_approach_volume``) and leaving it on the movement's exit street
(``midblock_exit_volume``), from the City's counts between intersections.

Each comes from the nearest counted block along the street with that leg's
name, the block touching the intersection first (``*_km`` 0), and then those
starting within ``MIDBLOCK_MAX_KM`` (Henry, 2026-12-20); ``*_km`` is the walk
to the block's near end. A block's count is used if its last day is before the
example's date and it has the example's hour, kind of day (weekday or weekend)
and direction; of several on the block, the latest. ``*_years`` is its age.

A count names its direction by compass (``NB``), so it heads towards the
intersection if that heading is less than 90 degrees from the block's own
bearing towards it. Within ``CROSSWISE_DEG`` of a right angle the label can't
tell, and the count isn't used.

``midblock_tables`` registers the relation ``midblock_nearby``;
``midblock_cte`` gives the ``midblock`` CTE over ``usable``.
"""

from __future__ import annotations

from math import cos, radians
from pathlib import Path

import duckdb
import pandas as pd

from traffic_sim.network_features import street_blocks
from traffic_sim.staging import sql_string

MIDBLOCK = "staged/midblock_volumes.parquet"  # optional: absent until fetched
MIDBLOCK_MAX_KM = 1.0
CROSSWISE_DEG = 10.0
HEADINGS = {"NB": 0, "EB": 90, "SB": 180, "WB": 270}


def midblock_tables(
    con: duckdb.DuckDBPyConnection,
    data_dir: Path,
    ends: pd.DataFrame,
    counted: set[int],
) -> None:
    """Register ``midblock_nearby`` on ``con``: per ``counted`` intersection and
    side, the hourly volumes of the midblock counts along the street."""
    table = Path(data_dir) / MIDBLOCK
    if not table.is_file():
        print(f"no {MIDBLOCK}: the midblock columns are blank")
        con.execute("""CREATE TEMP TABLE midblock_nearby (
            centreline_intersection_id BIGINT, side VARCHAR, distance_km DOUBLE,
            midblock_count_id BIGINT, last_day DATE, is_weekend BOOLEAN,
            hour INTEGER, towards BOOLEAN, volume DOUBLE)""")
        return
    blocks = street_blocks(ends, counted, MIDBLOCK_MAX_KM)
    limit = cos(radians(90 - CROSSWISE_DEG))
    facing = pd.DataFrame(
        [
            (block.Index, direction, along > 0)
            for block in blocks.itertuples()
            for direction, heading in HEADINGS.items()
            if abs(along := cos(radians(heading - block.bearing_towards))) > limit
        ],
        columns=["block", "direction", "towards"],
    )
    con.register("midblock_blocks", blocks.rename_axis("block").reset_index())
    con.register("midblock_facing", facing)
    con.execute(f"""CREATE TEMP TABLE midblock_nearby AS
        SELECT b.centreline_intersection_id, b.side, b.distance_km,
            m.midblock_count_id, m.last_day, m.is_weekend, m.hour, f.towards,
            -- Two labels can head the same way on a diagonal block.
            max(m.volume) AS volume
        FROM midblock_blocks AS b
        JOIN midblock_facing AS f USING (block)
        JOIN read_parquet({sql_string(table)}) AS m
            ON m.centreline_segment_id = b.segment AND m.direction = f.direction
        GROUP BY ALL""")


def midblock_cte() -> str:
    """The ``midblock`` CTE: per example intersection, date, hour, side and
    whether vehicles head ``towards`` the intersection there, the count used."""
    return """midblock AS (
                    SELECT k.*, m.side, m.towards, m.volume, m.distance_km,
                        m.last_day,
                        date_diff('day', m.last_day, k.count_date) / 365.25 AS years
                    FROM (SELECT DISTINCT centreline_intersection_id, count_date,
                            CAST(hour(hour_start) AS INTEGER) AS hour
                        FROM usable) AS k
                    JOIN midblock_nearby AS m
                        ON m.centreline_intersection_id
                            = k.centreline_intersection_id
                        AND m.hour = k.hour AND m.last_day < k.count_date
                        AND m.is_weekend = (isodow(k.count_date) > 5)
                    QUALIFY row_number() OVER (
                        PARTITION BY k.centreline_intersection_id, k.count_date,
                            k.hour, m.side, m.towards
                        ORDER BY m.distance_km, m.last_day DESC,
                            m.midblock_count_id DESC) = 1
                )"""
