"""The marts stage (ADR-0010): joined, model-ready Parquet tables."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb

from traffic_sim.raw import BuildError
from traffic_sim.staging import sql_string


def study_area_sql(study_area: Path) -> str:
    """A scalar SQL subquery for the Study Area polygon, from its GeoJSON file."""
    if not study_area.is_file():
        raise BuildError(f"missing Study Area file: {study_area}")
    # GeoJSON coordinates are always WGS84 lon/lat (RFC 7946), i.e. OGC:CRS84.
    features = json.loads(study_area.read_text())["features"]
    polygons = ", ".join(
        f"ST_GeomFromGeoJSON({sql_string(json.dumps(feature['geometry']))})"
        for feature in features
    )
    return (
        "(SELECT ST_SetCRS(ST_Union_Agg(g), 'OGC:CRS84') "
        f"FROM (SELECT unnest([{polygons}]) AS g))"
    )


def build_signals_mart(
    con: duckdb.DuckDBPyConnection, staged_dir: Path, marts_dir: Path, study_area: Path
) -> Path:
    """Signals with an in-Study-Area flag."""
    out = marts_dir / "signals.parquet"
    con.execute(
        f"""
        COPY (
            SELECT
                px,
                location,
                signal_system,
                control_mode,
                ST_Contains({study_area_sql(study_area)}, location) AS in_study_area,
                provenance
            FROM read_parquet({sql_string(staged_dir / "signals.parquet")})
            ORDER BY px
        ) TO {sql_string(out)} (FORMAT parquet)
        """
    )
    return out
