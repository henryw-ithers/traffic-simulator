"""Hand-made 3D Massing raw files in the City's published layouts (issue #44).

Each year is a zip holding one shapefile of building footprints, laid out as
the City published that year:

- 2016: ``3DMassing_2016_WGS84.*`` in EPSG:4326, height in ``EleZ``;
- 2017 to 2025: ``3DMassing_<year>_WGS84.*`` or (2021 on)
  ``3DMassingShapefile_<year>_WGS84.*`` in EPSG:3857, the average roof height
  in ``AVG_HEIGHT`` beside a taller ``MAX_HEIGHT``;
- 2026: in EPSG:3857, height in ``bldgheight``, each building mapped as two
  identical rows sharing a ``buildingid``.
"""

from __future__ import annotations

import math
import tempfile
import zipfile
from pathlib import Path

import duckdb

DOWNLOAD_DATE = "2026-12-14"
YEARS = [2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2025, 2026]

# (centre longitude, centre latitude, width east-west in m, depth north-south
# in m, height in m)
Building = tuple[float, float, float, float, float]

M_PER_DEGREE_LAT = 111_132.0


def offset(lon: float, lat: float, east_m: float, north_m: float) -> tuple:
    """The point ``east_m`` east and ``north_m`` north of (lon, lat)."""
    m_per_degree_lon = M_PER_DEGREE_LAT * math.cos(math.radians(lat))
    return lon + east_m / m_per_degree_lon, lat + north_m / M_PER_DEGREE_LAT


def footprint_wkt(building: Building) -> str:
    lon, lat, width, depth, _ = building
    corners = [
        offset(lon, lat, dx * width / 2, dy * depth / 2)
        for dx, dy in [(-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1)]
    ]
    return "POLYGON((" + ", ".join(f"{x} {y}" for x, y in corners) + "))"


def layout_sql(year: int, buildings: list[Building]) -> tuple[str, str]:
    """The query writing ``year``'s rows, and its CRS."""
    rows = ", ".join(
        f"({k}, {b[4]}, '{footprint_wkt(b)}')" for k, b in enumerate(buildings)
    )
    source = f"(VALUES {rows}) AS t(id, height, wkt)"
    lonlat = "ST_GeomFromText(wkt)"
    mercator = f"ST_Transform({lonlat}, 'EPSG:4326', 'EPSG:3857')"
    if year == 2016:
        return (
            f"SELECT 100.0 + height AS Elevation, 100.0 AS Z, height AS EleZ, "
            f"{lonlat} AS geom FROM {source}",
            "EPSG:4326",
        )
    if year == 2026:
        return (
            f"SELECT 4000000 + id AS buildingid, 'City Planning' AS source, "
            f"height AS bldgheight, {mercator} AS geom "
            f"FROM {source}, (SELECT unnest([1, 2])) AS piece",
            "EPSG:3857",
        )
    return (
        f"SELECT 0.0 AS MIN_HEIGHT, height + 10 AS MAX_HEIGHT, "
        f"height AS AVG_HEIGHT, {mercator} AS geom FROM {source}",
        "EPSG:3857",
    )


def write_massing(
    raw_dir: Path,
    snapshots: dict[int, list[Building]],
    download_date: str = DOWNLOAD_DATE,
) -> None:
    """Write one shapefile zip per year in ``snapshots``."""
    folder = raw_dir / "3d-massing" / download_date
    folder.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("INSTALL spatial")
    con.execute("LOAD spatial")
    con.execute("SET geometry_always_xy = true")
    for year, buildings in snapshots.items():
        stem = (
            f"3DMassingShapefile_{year}_WGS84"
            if year >= 2021
            else f"3DMassing_{year}_WGS84"
        )
        query, crs = layout_sql(year, buildings)
        with tempfile.TemporaryDirectory() as tmp:
            con.execute(f"""
                COPY ({query}) TO '{Path(tmp) / f"{stem}.shp"}'
                (FORMAT gdal, DRIVER 'ESRI Shapefile', SRS '{crs}')
                """)
            with zipfile.ZipFile(
                folder / f"3DMassingShapefile_{year}_WGS84.zip", "w"
            ) as archive:
                archive.writestr("README_Metadata.txt", "fixture\n")
                for path in sorted(Path(tmp).iterdir()):
                    archive.write(path, path.name)
    con.close()
