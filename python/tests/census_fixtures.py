"""Hand-made Statistics Canada census files (issue #45), laid out as fetch
saves them: each census's Geographic Attribute File (a zipped CSV, or for 2011
a zipped Excel workbook) and its dissemination block boundary file (a zipped
shapefile in Statistics Canada Lambert, EPSG:3347).

A block is ``(block id, population, land area in km², polygon)``, the polygon a
list of ``(lon, lat)`` corners.
"""

import csv
import tempfile
import zipfile
from pathlib import Path

from traffic_sim.pipeline import connect
from traffic_sim.raw import CENSUSES

Block = tuple[str, int, float, list[tuple[float, float]]]

CENSUS_DOWNLOAD = "2026-12-14"

# Headers as published: English and French names joined by an underscore, with
# columns the build doesn't read around the ones it does.
HEADERS = {
    2011: ["PRuid", "CSDuid", "DAuid", "DBuid", "DBpop2011", "DBtdwell2011",
           "DBarea"],
    2016: ["PRUID_PRIDU", "CSDUID_SDRIDU", "DAUID_ADIDU", "DBUID_IDIDU",
           "DBPOP2016_IDPOP2016", "DBTDWELL2016_IDTLOG2016",
           "DBAREA2016_IDSUP2016"],
    2021: ["PRUID_PRIDU", "CSDUID_SDRIDU", "DAUID_ADIDU", "DBUID_IDIDU",
           "DBDGUID_IDIDUGD", "DBPOP2021_IDPOP2021", "DBTDWELL2021_IDTLOG2021",
           "DBAREA2021_IDSUP2021"],
}  # fmt: skip


def _row(year: int, block: Block) -> list[str]:
    block_id, population, area, _ = block
    values = {"DBUID": block_id, "DBDGUID": f"2021S0513{block_id}",
              "DBPOP": str(population), "DBAREA": f"{area}", "DBTDWELL": "0",
              "PRUID": "35", "CSDUID": "3520005", "DAUID": block_id[:8]}  # fmt: skip
    return [
        next(v for k, v in values.items() if name.upper().startswith(k))
        for name in HEADERS[year]
    ]


def write_census(raw_dir: Path, year: int, blocks: list[Block]) -> None:
    [census] = [c for c in CENSUSES if c.year == year]
    folder = raw_dir / "statcan-census" / CENSUS_DOWNLOAD
    folder.mkdir(parents=True, exist_ok=True)
    stem = census.boundaries.filename.removesuffix(".zip")
    with tempfile.TemporaryDirectory() as tmp, connect() as con:
        tmp_dir = Path(tmp)
        if year == 2011:
            table = tmp_dir / f"{stem}_gaf.xlsx"
            con.execute("INSTALL excel")
            con.execute("LOAD excel")
            values = ", ".join(
                "(" + ", ".join(f"'{v}'" for v in _row(year, b)) + ")" for b in blocks
            )
            names = ", ".join(f'"{h}"' for h in HEADERS[year])
            con.execute(
                f"COPY (SELECT * FROM (VALUES {values}) AS t({names})) "
                f"TO '{table.as_posix()}' (FORMAT xlsx, HEADER true)"
            )
        else:
            table = tmp_dir / f"{year}_92-151_X.csv"
            with table.open("w", newline="", encoding="latin-1") as handle:
                writer = csv.writer(handle)
                writer.writerow(HEADERS[year])
                writer.writerows(_row(year, b) for b in blocks)
        with zipfile.ZipFile(folder / census.attributes.filename, "w") as archive:
            archive.write(table, table.name)
        shp = tmp_dir / f"{stem}.shp"
        polygons = " UNION ALL ".join(
            f"SELECT '{b[0]}' AS DBUID, ST_Transform(ST_GeomFromText('POLYGON(("
            + ", ".join(f"{x} {y}" for x, y in [*b[3], b[3][0]])
            + "))'), 'OGC:CRS84', 'EPSG:3347') AS geom"
            for b in blocks
        )
        con.execute(
            f"COPY ({polygons}) TO '{shp.as_posix()}' "
            "(FORMAT GDAL, DRIVER 'ESRI Shapefile', SRS 'EPSG:3347')"
        )
        with zipfile.ZipFile(folder / census.boundaries.filename, "w") as archive:
            for part in tmp_dir.glob(f"{stem}.*"):
                archive.write(part, part.name)
