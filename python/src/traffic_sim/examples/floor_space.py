"""Floor space feature (issue #44, group 3 of #40): ``floor_space_500m_m2``,
the estimated floor space of the buildings within 500 m of the intersection,
from the City's 3D Massing (``staged/massing_buildings.parquet``).

A building counts whole if the centre of its footprint is within 500 m
(straight-line) of the intersection, and not at all otherwise. Its floor space
is its footprint area times its height over 3 m a storey
(``massing.STOREY_HEIGHT_M``): the massing has heights but no storeys, and no
use attribute, so the floor space is one total.

Point in time: a count uses the latest snapshot published on or before its date
(``raw.MASSING_PUBLISHED``), and ``floor_space_snapshot_date`` records that
day, for the leak audit (never a feature). Counts before the first snapshot was
published (2016-11-15) are blank. With no massing staged, every count is blank.

``floor_space_tables`` registers ``massing_centres``; ``floor_space_ctes``
gives the ``floor_space_snapshot`` and ``floor_space`` CTEs over ``usable``.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from traffic_sim.examples.businesses import RADIUS_M
from traffic_sim.marts import projected
from traffic_sim.staging import sql_string

MASSING = "staged/massing_buildings.parquet"


def floor_space_tables(con: duckdb.DuckDBPyConnection, data_dir: Path) -> None:
    """Register ``massing_centres`` on ``con``: each building's snapshot date,
    projected centre (``x``, ``y``, metres), its ``RADIUS_M`` grid cell and
    floor space; empty with no massing staged."""
    path = Path(data_dir) / MASSING
    if not path.is_file():
        print(f"no {MASSING}: floor space is blank")
        con.execute("""
            CREATE OR REPLACE TEMP TABLE massing_centres (snapshot_date DATE,
                x DOUBLE, y DOUBLE, cell_x BIGINT, cell_y BIGINT,
                floor_space_m2 DOUBLE)
            """)
        return
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE massing_centres AS
        SELECT snapshot_date, x, y,
            CAST(floor(x / {RADIUS_M}) AS BIGINT) AS cell_x,
            CAST(floor(y / {RADIUS_M}) AS BIGINT) AS cell_y, floor_space_m2
        FROM (
            SELECT snapshot_date, ST_X(p) AS x, ST_Y(p) AS y, floor_space_m2
            FROM (SELECT *, {projected("centre")} AS p
                FROM read_parquet({sql_string(path)}))
        )
        """)


def floor_space_ctes(intersections: str) -> str:
    """The ``floor_space_snapshot``, ``floor_space_totals`` and ``floor_space``
    CTEs over ``usable`` and the ``intersections`` relation: one row per
    intersection and count date with a snapshot on or before it."""
    return f"""-- Issue #44. The latest snapshot published on or before each count.
                floor_space_snapshot AS (
                    SELECT k.centreline_intersection_id, k.count_date,
                        max(m.snapshot_date) AS snapshot_date
                    FROM (SELECT DISTINCT centreline_intersection_id, count_date
                        FROM usable) AS k
                    JOIN (SELECT DISTINCT snapshot_date FROM massing_centres) AS m
                        ON m.snapshot_date <= k.count_date
                    GROUP BY ALL
                ),
                -- Buildings whose centre is within the radius, found through
                -- the grid cells around the intersection's; once per
                -- intersection and snapshot.
                floor_space_totals AS (
                    SELECT s.centreline_intersection_id, s.snapshot_date,
                        coalesce(sum(b.floor_space_m2) FILTER (
                            WHERE (b.x - s.x) ^ 2 + (b.y - s.y) ^ 2
                                <= {RADIUS_M} ^ 2), 0) AS floor_space_500m_m2
                    FROM (
                        SELECT DISTINCT f.centreline_intersection_id, f.snapshot_date,
                            ST_X({projected("i.location")}) AS x,
                            ST_Y({projected("i.location")}) AS y
                        FROM floor_space_snapshot AS f
                        JOIN {intersections} AS i ON i.centreline_intersection_id
                            = f.centreline_intersection_id
                    ) AS s
                    CROSS JOIN (SELECT unnest([-1, 0, 1]) AS dx) AS gx
                    CROSS JOIN (SELECT unnest([-1, 0, 1]) AS dy) AS gy
                    LEFT JOIN massing_centres AS b
                        ON b.snapshot_date = s.snapshot_date
                        AND b.cell_x = CAST(floor(s.x / {RADIUS_M}) AS BIGINT) + gx.dx
                        AND b.cell_y = CAST(floor(s.y / {RADIUS_M}) AS BIGINT) + gy.dy
                    GROUP BY ALL
                ),
                floor_space AS (
                    SELECT s.*, t.floor_space_500m_m2
                    FROM floor_space_snapshot AS s
                    JOIN floor_space_totals AS t
                        ON t.centreline_intersection_id = s.centreline_intersection_id
                        AND t.snapshot_date = s.snapshot_date
                )"""
