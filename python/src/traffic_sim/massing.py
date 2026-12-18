"""The City's 3D Massing in the staged stage (issue #44).

``stage_massing`` reads each yearly snapshot's shapefile (2016 to 2025, none for
2024) and writes ``staged/massing_buildings.parquet``, one row per building and
snapshot. The examples' floor space (``traffic_sim.examples.floor_space``)
reads it.

The snapshots' layout changes over the years: the height column is ``EleZ``
(2016) or ``AVG_HEIGHT`` (2017 on), and the geometry is in EPSG:4326 (2016) or
EPSG:3857 (2017 on) despite the files' ``WGS84`` names. None has a use or
storey attribute.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import duckdb

from traffic_sim.marts import PROJECTED_CRS
from traffic_sim.raw import (
    MASSING,
    MASSING_PUBLISHED,
    MASSING_RESOURCE_IDS,
    BuildError,
    RawFile,
    downloads,
    massing_shapefile,
)
from traffic_sim.staging import provenance_sql, sql_string

HEIGHT_COLUMNS = ["EleZ", "AVG_HEIGHT"]
"""A building's height above ground in metres, by the column each year names
it. ``AVG_HEIGHT`` is the average roof height; ``MAX_HEIGHT`` would count
spires and rooftop structures."""

STOREY_HEIGHT_M = 3.0
"""Metres per storey, to estimate floor space from a building's height."""


def building_rows_sql(con: duckdb.DuckDBPyConnection, year: int, raw: RawFile) -> str:
    """A query giving ``snapshot_date`` (the day it was published), ``height_m``
    and ``footprint`` (in ``PROJECTED_CRS``) for each building of one snapshot."""
    with zipfile.ZipFile(raw.path) as archive:
        members = [n for n in archive.namelist() if n.lower().endswith(".shp")]
    if len(members) != 1:
        raise BuildError(
            f"{raw.path} ({raw.source.name}) should hold one shapefile, "
            f"found {members}; the published layout may have changed."
        )
    relation = f"ST_Read({sql_string(f'/vsizip/{raw.path.as_posix()}/{members[0]}')})"
    described = {
        row[0]: row[1]
        for row in con.execute(f"DESCRIBE SELECT * FROM {relation}").fetchall()
    }
    heights = [column for column in HEIGHT_COLUMNS if column in described]
    crs = re.fullmatch(r"GEOMETRY\('(.+)'\)", described.get("geom", ""))
    if not heights or not crs:
        raise BuildError(
            f"{raw.path} ({raw.source.name}) has no height column "
            f"({', '.join(HEIGHT_COLUMNS)}) or no geometry CRS; "
            "the published layout may have changed."
        )
    footprint = (
        f"ST_Force2D(ST_Transform(geom, {sql_string(crs.group(1))}, "
        f"{sql_string(PROJECTED_CRS)}))"
    )
    published = sql_string(MASSING_PUBLISHED[year].isoformat())
    return f"""
        SELECT DATE {published} AS snapshot_date, {heights[0]} AS height_m,
            {footprint} AS footprint
        FROM {relation}
        """


def stage_massing(
    con: duckdb.DuckDBPyConnection, raw_dir: Path, staged_dir: Path
) -> Path | None:
    """``staged/massing_buildings.parquet``: ``snapshot_date``, ``height_m``,
    ``footprint_m2``, ``floor_space_m2`` (footprint times height over
    ``STOREY_HEIGHT_M``), ``centre`` (the footprint's centroid, lon/lat) and
    ``provenance`` (every year's download).

    Skipped, returning None, when no snapshot is downloaded; raises BuildError
    if only some years are.
    """
    found = {
        year: downloads(raw_dir, MASSING, massing_shapefile(year))[-1:]
        for year in MASSING_RESOURCE_IDS
    }
    if not any(found.values()):
        print("no 3D Massing downloaded: skipping staged/massing_buildings")
        return None
    if missing := [massing_shapefile(y).filename for y, f in found.items() if not f]:
        raise BuildError(
            f"missing raw files for {MASSING.name}: {', '.join(missing)}. "
            "Run `traffic-sim fetch` first."
        )
    raws = {year: files[0] for year, files in found.items()}
    selects = " UNION ALL ".join(
        building_rows_sql(con, year, raw) for year, raw in raws.items()
    )
    out = staged_dir / "massing_buildings.parquet"
    con.execute(f"""
        COPY (
            SELECT snapshot_date, height_m, ST_Area(footprint) AS footprint_m2,
                ST_Area(footprint) * height_m / {STOREY_HEIGHT_M} AS floor_space_m2,
                ST_SetCRS(ST_Transform(ST_Centroid(footprint),
                    {sql_string(PROJECTED_CRS)}, 'OGC:CRS84'), 'OGC:CRS84') AS centre,
                {provenance_sql(*raws.values())} AS provenance
            FROM ({selects})
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    return out
