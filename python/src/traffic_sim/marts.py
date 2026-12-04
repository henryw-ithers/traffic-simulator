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
    """Signals with an in-Study-Area flag and their Centreline intersection.

    A signal's NODE_ID is its Centreline intersection ID. Signals whose NODE_ID
    is missing or not in the Intersection File keep a null
    ``centreline_intersection_id`` here and are listed, with the reason, in
    ``unmatched_signals``.
    """
    out = marts_dir / "signals.parquet"
    unmatched_out = marts_dir / "unmatched_signals.parquet"
    signals = f"read_parquet({sql_string(staged_dir / 'signals.parquet')})"
    intersections = (
        f"read_parquet({sql_string(staged_dir / 'centreline_intersections.parquet')})"
    )
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE signal_matches AS
        SELECT
            s.*,
            i.centreline_intersection_id AS matched_intersection_id,
            list_distinct(list_concat(
                s.provenance,
                (SELECT any_value(provenance) FROM {intersections})
            )) AS joined_provenance
        FROM {signals} AS s
        LEFT JOIN {intersections} AS i USING (centreline_intersection_id)
        """)
    con.execute(f"""
        COPY (
            SELECT
                px,
                location,
                signal_system,
                control_mode,
                matched_intersection_id AS centreline_intersection_id,
                ST_Contains({study_area_sql(study_area)}, location) AS in_study_area,
                joined_provenance AS provenance
            FROM signal_matches
            ORDER BY px
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    con.execute(f"""
        COPY (
            SELECT
                px,
                centreline_intersection_id AS signal_node_id,
                CASE
                    WHEN centreline_intersection_id IS NULL THEN 'no_node_id'
                    ELSE 'node_id_not_in_centreline'
                END AS reason,
                joined_provenance AS provenance
            FROM signal_matches
            WHERE matched_intersection_id IS NULL
            ORDER BY px
        ) TO {sql_string(unmatched_out)} (FORMAT parquet)
        """)
    return out


def build_centreline_intersections_mart(
    con: duckdb.DuckDBPyConnection, staged_dir: Path, marts_dir: Path, study_area: Path
) -> Path:
    """Centreline intersections with an in-Study-Area flag."""
    out = marts_dir / "centreline_intersections.parquet"
    con.execute(f"""
        COPY (
            SELECT
                centreline_intersection_id,
                intersection_name,
                classification,
                location,
                ST_Contains({study_area_sql(study_area)}, location) AS in_study_area,
                provenance
            FROM read_parquet(
                {sql_string(staged_dir / "centreline_intersections.parquet")}
            )
            ORDER BY centreline_intersection_id
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    return out
