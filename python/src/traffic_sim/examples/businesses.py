"""Businesses feature (issue #43, a group of spec #40): ``businesses_500m``,
the number of businesses (``traffic_sim.businesses``) within 500 m
(straight-line) of the intersection in the latest OpenStreetMap January 1
snapshot on or before the count date, and ``businesses_snapshot_date``, that
snapshot's date (for the leak audit; never a feature). Both are null for a
count dated before the first staged snapshot (1 January 2014), or with no
snapshots staged.

``business_tables`` registers ``osm_businesses``, the staged businesses with
their projected coordinates; ``businesses_cte`` gives the ``businesses`` CTE,
one row per intersection and count date in ``usable``.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from traffic_sim.marts import projected
from traffic_sim.staging import sql_string

BUSINESSES = "staged/osm_businesses.parquet"  # optional: absent without snapshots
RADIUS_M = 500
"""How far from the intersection a business, or a building's floor space
(``floor_space``), counts, in metres."""


def business_tables(con: duckdb.DuckDBPyConnection, data_dir: Path) -> None:
    """Register ``osm_businesses`` (``snapshot_date``, ``x``, ``y`` in metres)
    from ``data_dir``'s staged businesses, empty if there are none."""
    path = Path(data_dir) / BUSINESSES
    source = (
        # The cast: Parquet stores an empty geometry column as BLOB.
        f"""SELECT snapshot_date, {projected("CAST(location AS GEOMETRY)")} AS xy
            FROM read_parquet({sql_string(path)})"""
        if path.is_file()
        else "SELECT NULL::DATE AS snapshot_date, NULL::GEOMETRY AS xy LIMIT 0"
    )
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE osm_businesses AS
        SELECT snapshot_date, ST_X(xy) AS x, ST_Y(xy) AS y FROM ({source})
        """)


def businesses_cte(intersections: str) -> str:
    """The ``businesses`` CTE over ``usable``, ``osm_businesses`` and the
    ``intersections`` relation. Businesses are matched through a grid of
    ``RADIUS_M`` cells, so each intersection looks only at the 9 cells round
    its own."""
    r = RADIUS_M
    return f"""business_snapshot AS (
                    SELECT k.centreline_intersection_id, k.count_date,
                        max(s.snapshot_date) AS snapshot_date
                    FROM (SELECT DISTINCT centreline_intersection_id, count_date
                        FROM usable) AS k
                    JOIN (SELECT DISTINCT snapshot_date FROM osm_businesses) AS s
                        ON s.snapshot_date <= k.count_date
                    GROUP BY ALL
                ),
                business_cell AS (
                    SELECT snapshot_date, x, y,
                        CAST(floor(x / {r}) AS BIGINT) AS cx,
                        CAST(floor(y / {r}) AS BIGINT) AS cy
                    FROM osm_businesses
                ),
                business_point AS (
                    SELECT p.centreline_intersection_id, p.snapshot_date,
                        ST_X(p.xy) AS x, ST_Y(p.xy) AS y
                    FROM (
                        SELECT DISTINCT s.centreline_intersection_id,
                            s.snapshot_date, {projected("i.location")} AS xy
                        FROM business_snapshot AS s
                        JOIN {intersections} AS i
                            ON i.centreline_intersection_id
                                = s.centreline_intersection_id
                    ) AS p
                ),
                business_near AS (
                    SELECT p.centreline_intersection_id, p.snapshot_date,
                        count(b.x) FILTER (
                            (b.x - p.x) ** 2 + (b.y - p.y) ** 2 <= {r} ** 2
                        ) AS businesses_500m
                    FROM business_point AS p
                    CROSS JOIN range(-1, 2) AS dx(dx)
                    CROSS JOIN range(-1, 2) AS dy(dy)
                    LEFT JOIN business_cell AS b
                        ON b.snapshot_date = p.snapshot_date
                        AND b.cx = CAST(floor(p.x / {r}) AS BIGINT) + dx.dx
                        AND b.cy = CAST(floor(p.y / {r}) AS BIGINT) + dy.dy
                    GROUP BY ALL
                ),
                businesses AS (
                    SELECT s.centreline_intersection_id, s.count_date,
                        s.snapshot_date AS businesses_snapshot_date,
                        CAST(n.businesses_500m AS INTEGER) AS businesses_500m
                    FROM business_snapshot AS s
                    JOIN business_near AS n
                        ON n.centreline_intersection_id = s.centreline_intersection_id
                        AND n.snapshot_date = s.snapshot_date
                )"""
