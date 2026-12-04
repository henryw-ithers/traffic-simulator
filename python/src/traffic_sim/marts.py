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


TURNING_VOLUME_KEYS = (
    "count_id, count_date, location_name, centreline_type, centreline_id, px"
)


def build_turning_volumes_marts(
    con: duckdb.DuckDBPyConnection, staged_dir: Path, marts_dir: Path, study_area: Path
) -> tuple[Path, Path]:
    """Motor-vehicle (cars + truck + bus) turning volumes from every TMC, at
    15-minute and clock-hour resolution, each count flagged for the Study Area.

    8-hour counts have gaps, so some clock hours are only partly counted. Hourly
    rows keep those hours: ``volume`` is the sum of the bins actually counted,
    ``bins_counted`` says how many of the four there were, and ``is_full_hour``
    is true only when all four were. Filter on it for true hourly volumes.
    """
    staged = f"read_parquet({sql_string(staged_dir / 'tmc.parquet')})"
    min15 = marts_dir / "turning_volumes_15min.parquet"
    con.execute(f"""
        COPY (
            WITH counts AS (
                -- One point-in-polygon test per count, not per row.
                SELECT count_id, ST_Contains({study_area_sql(study_area)}, location)
                    AS in_study_area
                FROM (SELECT DISTINCT count_id, location FROM {staged})
            )
            SELECT
                {TURNING_VOLUME_KEYS},
                any_value(location) AS location,
                any_value(in_study_area) AS in_study_area,
                bin_start,
                bin_end,
                approach,
                movement,
                CAST(sum(volume) AS INTEGER) AS volume,
                list_distinct(flatten(list(provenance))) AS provenance
            FROM {staged}
            JOIN counts USING (count_id)
            WHERE mode IN ('cars', 'truck', 'bus')
            GROUP BY ALL
            ORDER BY count_id, bin_start, approach, movement
        ) TO {sql_string(min15)} (FORMAT parquet)
        """)
    hourly = marts_dir / "turning_volumes_hourly.parquet"
    con.execute(f"""
        COPY (
            SELECT
                {TURNING_VOLUME_KEYS},
                any_value(location) AS location,
                any_value(in_study_area) AS in_study_area,
                date_trunc('hour', bin_start) AS hour_start,
                approach,
                movement,
                CAST(sum(volume) AS INTEGER) AS volume,
                CAST(count(DISTINCT bin_start) AS INTEGER) AS bins_counted,
                count(DISTINCT bin_start) = 4 AS is_full_hour,
                list_distinct(flatten(list(provenance))) AS provenance
            FROM read_parquet({sql_string(min15)})
            GROUP BY ALL
            ORDER BY count_id, hour_start, approach, movement
        ) TO {sql_string(hourly)} (FORMAT parquet)
        """)
    return min15, hourly
