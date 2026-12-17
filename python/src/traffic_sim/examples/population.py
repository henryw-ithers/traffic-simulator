"""Population features (issue #45, a group of #40):
``census_block_population``, the people living in the census dissemination
blocks touching the intersection, and ``census_block_density``, their
population over their combined land area, in people per km².

A block touches the intersection if it lies within ``TOUCHING_M`` of the
intersection's point (block boundaries roughly follow street centrelines, so
the blocks around a corner meet at it). A count uses the latest census whose
census day is on or before its date, with that census's blocks and
boundaries; counts before the 2011 census, or with no census files built, are
blank. ``census_year`` names the census used, for the leak audit.

``population_tables`` registers ``census_days`` and ``census_touching``;
``population_cte`` gives the ``population`` CTE.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from traffic_sim.marts import projected
from traffic_sim.staging import sql_string

CENSUS_BLOCKS = "staged/census_blocks.parquet"  # optional: absent until fetched

TOUCHING_M = 5.0
"""How near the intersection's point a block must come to touch it."""


def population_tables(
    con: duckdb.DuckDBPyConnection, data_dir: Path, intersections: str, hourly: str
) -> None:
    """Register ``census_days`` (each census's day) and ``census_touching``
    (per counted intersection and census, the touching blocks' population and
    land area) on ``con``. Both empty without ``CENSUS_BLOCKS``."""
    blocks = data_dir / CENSUS_BLOCKS
    if not blocks.is_file():
        con.execute("""
            CREATE OR REPLACE TEMP TABLE census_touching (
                centreline_intersection_id BIGINT, census_year INTEGER,
                population BIGINT, land_area_km2 DOUBLE)
            """)
        con.execute("""
            CREATE OR REPLACE TEMP TABLE census_days (
                census_year INTEGER, census_day DATE)
            """)
        return
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE census_days AS
        SELECT DISTINCT census_year, census_day
        FROM read_parquet({sql_string(blocks)})
        """)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE census_touching AS
        WITH points AS (
            SELECT i.centreline_intersection_id, {projected("i.location")} AS xy
            FROM {intersections} AS i
            WHERE i.centreline_intersection_id IN (
                SELECT centreline_intersection_id FROM {hourly})
        ),
        census AS (
            SELECT census_year, population, land_area_km2,
                {projected("geometry")} AS xy
            FROM read_parquet({sql_string(blocks)})
        )
        SELECT p.centreline_intersection_id, c.census_year,
            sum(c.population) AS population, sum(c.land_area_km2) AS land_area_km2
        FROM points AS p
        JOIN census AS c ON ST_DWithin(c.xy, p.xy, {TOUCHING_M})
        GROUP BY ALL
        """)


def population_cte() -> str:
    """The ``population`` CTE over ``usable``, ``census_days`` and
    ``census_touching``."""
    return """-- The latest census on or before the count date.
                population AS (
                    SELECT k.centreline_intersection_id, k.count_date,
                        d.census_year,
                        c.population AS census_block_population,
                        c.population / nullif(c.land_area_km2, 0)
                            AS census_block_density
                    FROM (SELECT DISTINCT centreline_intersection_id, count_date
                        FROM usable) AS k
                    ASOF JOIN census_days AS d ON k.count_date >= d.census_day
                    LEFT JOIN census_touching AS c
                        ON c.centreline_intersection_id = k.centreline_intersection_id
                        AND c.census_year = d.census_year
                )"""
