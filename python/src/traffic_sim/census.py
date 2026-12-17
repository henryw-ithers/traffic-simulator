"""Statistics Canada census dissemination blocks (issue #45).

``stage_census_blocks`` writes ``staged/census_blocks.parquet``: one row per
dissemination block per census (2011, 2016 and 2021) near the Study Area, with
its population and land area (km²) from that census's Geographic Attribute
File and its boundary (lon/lat) from that census's dissemination block
boundary file. Block boundaries change between censuses, so each census's
blocks pair only with its own boundaries.

The attribute files' column names differ by census (``DBuid`` and
``DBpop2011``, ``DBUID_IDIDU`` and ``DBPOP2016_IDPOP2016``, ...), so columns are
found by prefix: ``DBUID``, ``DBPOP`` and ``DBAREA``. The boundary file's
projection is read from the file itself.
"""

from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

import duckdb

from traffic_sim.osm import study_area_aoi
from traffic_sim.raw import CENSUSES, STATCAN_CENSUS, BuildError, RawFile, downloads
from traffic_sim.staging import provenance_sql, sql_string

ATTRIBUTE_PREFIXES = {"block_id": "DBUID", "population": "DBPOP", "area": "DBAREA"}


def _member(raw: RawFile, suffix: str) -> str:
    """The zip's one member ending in ``suffix``."""
    with zipfile.ZipFile(raw.path) as archive:
        members = [n for n in archive.namelist() if n.lower().endswith(suffix)]
    if len(members) != 1:
        raise BuildError(
            f"{raw.path} ({raw.source.name}) should hold one {suffix} file, found "
            f"{members}; the published layout may have changed."
        )
    return members[0]


def _attributes(con: duckdb.DuckDBPyConnection, raw: RawFile, tmp: Path) -> str:
    """A relation of the attribute file's text columns, unzipped into ``tmp``."""
    is_excel = any(
        n.lower().endswith(".xlsx") for n in zipfile.ZipFile(raw.path).namelist()
    )
    member = _member(raw, ".xlsx" if is_excel else ".csv")
    path = tmp / Path(member).name
    with zipfile.ZipFile(raw.path) as archive:
        payload = archive.read(member)
    if not is_excel:
        # The CSVs are Windows-1252 (accented French names), which DuckDB's
        # latin-1 reader rejects; only IDs and numbers are read.
        payload = payload.decode("cp1252", errors="replace").encode("utf-8")
    path.write_bytes(payload)
    if is_excel:
        con.execute("INSTALL excel")
        con.execute("LOAD excel")
        # 2011's workbook has no header row; its first five columns follow the
        # record layout (Geographic Attribute File Reference Guide 2011, 92-151-G,
        # Table 4.1), which ships in the same zip.
        return (
            f"(SELECT * FROM read_xlsx({sql_string(path)}, header = false, "
            "all_varchar = true) AS t(DBuid, DBpop2011, DBtdwell2011, "
            "DBurdwell2011, DBarea))"
        )
    return f"read_csv({sql_string(path)}, header = true, all_varchar = true)"


def _columns(con: duckdb.DuckDBPyConnection, raw: RawFile, relation: str) -> dict:
    names = [
        row[0] for row in con.execute(f"DESCRIBE SELECT * FROM {relation}").fetchall()
    ]
    found = {}
    for key, prefix in ATTRIBUTE_PREFIXES.items():
        # 2016's header has a space after each comma.
        matches = [n for n in names if n.strip().upper().startswith(prefix)]
        if len(matches) != 1:
            raise BuildError(
                f"{raw.path} ({raw.source.name}) should have one column starting "
                f"{prefix}, found {matches} among {names}; the published layout "
                "may have changed."
            )
        found[key] = '"' + matches[0].replace('"', '""') + '"'
    return found


def stage_census_blocks(
    con: duckdb.DuckDBPyConnection, raw_dir: Path, staged_dir: Path, study_area: Path
) -> Path | None:
    """Write ``staged/census_blocks.parquet``; with no census files downloaded,
    print a message and write nothing. Raises BuildError if only some are."""
    found = {
        census.year: [downloads(raw_dir, STATCAN_CENSUS, r) for r in
                      (census.attributes, census.boundaries)]
        for census in CENSUSES
    }  # fmt: skip
    if not any(files for pair in found.values() for files in pair):
        print("no census files downloaded: skipping staged/census_blocks")
        return None
    missing = [
        f"{census.year} {resource.filename}"
        for census in CENSUSES
        for resource, files in zip(
            (census.attributes, census.boundaries), found[census.year], strict=True
        )
        if not files
    ]
    if missing:
        raise BuildError(
            "census files missing from "
            f"{raw_dir / STATCAN_CENSUS.name}/<YYYY-MM-DD>/: {', '.join(missing)}. "
            "Every census is needed, or a count would use an older one; see "
            "`traffic-sim fetch`."
        )
    xmin, ymin, xmax, ymax = study_area_aoi(study_area)
    aoi = f"ST_MakeEnvelope({xmin}, {ymin}, {xmax}, {ymax})"
    out = staged_dir / "census_blocks.parquet"
    selects = []
    with tempfile.TemporaryDirectory() as tmp:
        for census in CENSUSES:
            attributes_raw, boundaries_raw = (files[-1] for files in found[census.year])
            folder = Path(tmp) / str(census.year)
            folder.mkdir()
            attributes = _attributes(con, attributes_raw, folder)
            c = _columns(con, attributes_raw, attributes)
            shp = (
                f"/vsizip/{boundaries_raw.path.as_posix()}/"
                f"{_member(boundaries_raw, '.shp')}"
            )
            [(layers,)] = con.execute(
                f"SELECT layers FROM ST_Read_Meta({sql_string(shp)})"
            ).fetchall()
            crs = layers[0]["geometry_fields"][0]["crs"]["wkt"]
            boundaries = f"ST_Read({sql_string(shp)})"
            id_column = next(
                (
                    row[0]
                    for row in con.execute(
                        f"DESCRIBE SELECT * FROM {boundaries}"
                    ).fetchall()
                    if row[0].upper() == "DBUID"
                ),
                None,
            )
            if id_column is None:
                raise BuildError(
                    f"{boundaries_raw.path} ({STATCAN_CENSUS.name}) has no DBUID "
                    "field; the published layout may have changed."
                )
            con.execute(f"""
                CREATE OR REPLACE TEMP TABLE census_{census.year} AS
                SELECT b.block_id, b.geometry
                FROM (
                    SELECT CAST("{id_column}" AS VARCHAR) AS block_id,
                        ST_Transform(geom, {sql_string(crs)}, 'OGC:CRS84')
                            AS geometry
                    FROM {boundaries}
                    WHERE ST_Intersects(geom, ST_Transform({aoi}, 'OGC:CRS84',
                        {sql_string(crs)}))
                ) AS b
                """)
            con.execute(f"""
                CREATE OR REPLACE TEMP TABLE census_{census.year}_attributes AS
                SELECT trim({c["block_id"]}) AS block_id,
                    -- Blank or '.' for incompletely enumerated reserves
                    -- (none in Toronto).
                    CAST(nullif(nullif(trim({c["population"]}), ''), '.')
                        AS INTEGER) AS population,
                    CAST(nullif(trim({c["area"]}), '') AS DOUBLE) AS land_area_km2
                FROM {attributes}
                WHERE trim({c["block_id"]}) IN
                    (SELECT block_id FROM census_{census.year})
                """)
            [(unmatched, duplicated)] = con.execute(f"""
                SELECT
                    (SELECT count(*) FROM census_{census.year}
                        ANTI JOIN census_{census.year}_attributes USING (block_id)),
                    (SELECT count(*) - count(DISTINCT block_id)
                        FROM census_{census.year}_attributes)
                """).fetchall()
            if unmatched or duplicated:
                raise BuildError(
                    f"census {census.year}: {unmatched} boundary block(s) not in "
                    f"{attributes_raw.path}, {duplicated} repeated there"
                )
            selects.append(f"""
                SELECT {census.year} AS census_year,
                    DATE {sql_string(census.census_day.isoformat())} AS census_day,
                    block_id, a.population, a.land_area_km2, b.geometry,
                    {provenance_sql(attributes_raw, boundaries_raw)} AS provenance
                FROM census_{census.year} AS b
                JOIN census_{census.year}_attributes AS a USING (block_id)
                """)
        con.execute(f"""
            COPY (
                {" UNION ALL ".join(selects)}
                ORDER BY census_year, block_id
            ) TO {sql_string(out)} (FORMAT parquet)
            """)
    return out
