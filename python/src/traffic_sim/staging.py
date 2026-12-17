"""The staged stage (ADR-0010): one typed Parquet table per source dataset.

Each transform reads the latest raw download of its source, checks the
published columns it relies on are present, and writes
``<staged_dir>/<table>.parquet`` with a ``provenance`` column.
"""

from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

import duckdb

from traffic_sim.raw import (
    CENTRELINE,
    CENTRELINE_CSV,
    CYCLING_NETWORK,
    CYCLING_NETWORK_CSV,
    INTERSECTIONS,
    INTERSECTIONS_CSV,
    SIGNAL_TIMING,
    SIGNALS_CSV,
    TIMING_ZIP,
    TMC,
    TRAFFIC_SIGNALS,
    BuildError,
    RawFile,
    downloads,
    latest,
    latest_matching,
)


def sql_string(value: str | Path) -> str:
    """A SQL string literal."""
    return "'" + str(value).replace("'", "''") + "'"


def provenance_sql(*raw_files: RawFile) -> str:
    """A SQL expression for the provenance column: one struct per source download."""
    items = ", ".join(
        f"{{'dataset': {sql_string(raw.source.name)}, "
        f"'download_date': DATE {sql_string(raw.download_date.isoformat())}}}"
        for raw in raw_files
    )
    return f"[{items}]"


def read_csv_sql(path: Path) -> str:
    """Read a CSV as text columns; typing happens explicitly in each transform."""
    return f"read_csv({sql_string(path)}, header = true, all_varchar = true)"


def require_columns(
    con: duckdb.DuckDBPyConnection, raw: RawFile, relation: str, columns: list[str]
) -> None:
    described = con.execute(f"DESCRIBE SELECT * FROM {relation}").fetchall()
    present = {row[0] for row in described}
    missing = [column for column in columns if column not in present]
    if missing:
        raise BuildError(
            f"{raw.path} ({raw.source.name}) is missing expected column(s) "
            f"{', '.join(missing)}; the published layout may have changed."
        )


def none_text_as_null(column: str) -> str:
    """Toronto Open Data writes null text as the string 'None'."""
    return f"nullif(trim({column}), 'None')"


SIGNALS_COLUMNS = [
    "PX",
    "MAIN_STREET",
    "MIDBLOCK_ROUTE",
    "SIDE1_STREET",
    "SIDE2_STREET",
    "ACTIVATIONDATE",
    "SIGNALSYSTEM",
    "CONTROL_MODE",
    "GEO_ID",
    "NODE_ID",
    "geometry",
]


def stage_signals(
    con: duckdb.DuckDBPyConnection, raw_dir: Path, staged_dir: Path
) -> Path:
    """Traffic Signals Tabular, one row per signal, keyed by PX number."""
    raw = latest(raw_dir, TRAFFIC_SIGNALS, SIGNALS_CSV)
    relation = read_csv_sql(raw.path)
    require_columns(con, raw, relation, SIGNALS_COLUMNS)
    out = staged_dir / "signals.parquet"
    con.execute(f"""
        COPY (
            SELECT
                CAST(PX AS INTEGER) AS px,
                {none_text_as_null("MAIN_STREET")} AS main_street,
                {none_text_as_null("SIDE1_STREET")} AS side1_street,
                {none_text_as_null("SIDE2_STREET")} AS side2_street,
                {none_text_as_null("MIDBLOCK_ROUTE")} AS midblock_route,
                CAST({none_text_as_null("ACTIVATIONDATE")} AS DATE)
                    AS activation_date,
                CAST(NODE_ID AS BIGINT) AS centreline_intersection_id,
                CAST(GEO_ID AS BIGINT) AS centreline_segment_id,
                {none_text_as_null("SIGNALSYSTEM")} AS signal_system,
                {none_text_as_null("CONTROL_MODE")} AS control_mode,
                ST_SetCRS(
                    ST_PointOnSurface(ST_GeomFromGeoJSON(geometry)), 'OGC:CRS84'
                ) AS location,
                {provenance_sql(raw)} AS provenance
            FROM {relation}
            ORDER BY px
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    return out


SEGMENTS_COLUMNS = [
    "CENTRELINE_ID",
    "LINEAR_NAME_FULL",
    "FROM_INTERSECTION_ID",
    "TO_INTERSECTION_ID",
    "ONEWAY_DIR_CODE",
    "FEATURE_CODE",
    "FEATURE_CODE_DESC",
    "geometry",
]


def stage_centreline_segments(
    con: duckdb.DuckDBPyConnection, raw_dir: Path, staged_dir: Path
) -> Path:
    """Centreline segments, one row per segment ID.

    The layer includes non-road features (rail, rivers, trails); ``road_class``
    keeps the City's feature description so later stages can filter.
    ``oneway_dir_code`` is 1 (one-way along the digitized direction), -1
    (against it) or NULL (two-way).
    """
    raw = latest(raw_dir, CENTRELINE, CENTRELINE_CSV)
    relation = read_csv_sql(raw.path)
    require_columns(con, raw, relation, SEGMENTS_COLUMNS)
    out = staged_dir / "centreline_segments.parquet"
    con.execute(f"""
        COPY (
            SELECT
                CAST(CENTRELINE_ID AS BIGINT) AS centreline_segment_id,
                {none_text_as_null("LINEAR_NAME_FULL")} AS street_name,
                CAST(FROM_INTERSECTION_ID AS BIGINT) AS from_intersection_id,
                CAST(TO_INTERSECTION_ID AS BIGINT) AS to_intersection_id,
                {none_text_as_null("FEATURE_CODE_DESC")} AS road_class,
                CAST(FEATURE_CODE AS INTEGER) AS road_class_code,
                CAST(ONEWAY_DIR_CODE AS SMALLINT) AS oneway_dir_code,
                ST_SetCRS(ST_GeomFromGeoJSON(geometry), 'OGC:CRS84') AS geometry,
                {provenance_sql(raw)} AS provenance
            FROM {relation}
            ORDER BY centreline_segment_id
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    return out


INTERSECTIONS_COLUMNS = [
    "INTERSECTION_ID",
    "ELEVATION_ID",
    "INTERSECTION_DESC",
    "CLASSIFICATION",
    "CLASSIFICATION_DESC",
    "NUMBER_OF_ELEVATIONS",
    "ELEVATION_LEVEL",
    "geometry",
]


def stage_centreline_intersections(
    con: duckdb.DuckDBPyConnection, raw_dir: Path, staged_dir: Path
) -> Path:
    """Centreline intersections, one row per intersection ID.

    The Intersection File has one row per elevation of a multi-level
    intersection. The lowest elevation is kept so joins on the ID don't fan out.
    """
    raw = latest(raw_dir, INTERSECTIONS, INTERSECTIONS_CSV)
    relation = read_csv_sql(raw.path)
    require_columns(con, raw, relation, INTERSECTIONS_COLUMNS)
    out = staged_dir / "centreline_intersections.parquet"
    con.execute(f"""
        COPY (
            SELECT
                CAST(INTERSECTION_ID AS BIGINT) AS centreline_intersection_id,
                {none_text_as_null("INTERSECTION_DESC")} AS intersection_name,
                {none_text_as_null("CLASSIFICATION_DESC")} AS classification,
                {none_text_as_null("CLASSIFICATION")} AS classification_code,
                CAST(NUMBER_OF_ELEVATIONS AS INTEGER) AS number_of_elevations,
                ST_SetCRS(
                    ST_PointOnSurface(ST_GeomFromGeoJSON(geometry)), 'OGC:CRS84'
                ) AS location,
                {provenance_sql(raw)} AS provenance
            FROM {relation}
            QUALIFY row_number() OVER (
                PARTITION BY INTERSECTION_ID
                ORDER BY TRY_CAST(ELEVATION_LEVEL AS INTEGER) NULLS FIRST,
                    CAST(ELEVATION_ID AS BIGINT)
            ) = 1
            ORDER BY centreline_intersection_id
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    return out


TMC_COUNT_COLUMNS = [
    "count_id",
    "count_date",
    "location_name",
    "longitude",
    "latitude",
    "centreline_type",
    "centreline_id",
    "px",
    "start_time",
    "end_time",
]
# {approach}_appr_{mode}_{movement} for vehicles; peds and bikes have no movement.
TMC_VOLUME_COLUMNS = [
    f"{approach}_appr_{mode}_{movement}"
    for mode in ("cars", "truck", "bus")
    for approach in "nsew"
    for movement in "rtl"
] + [f"{approach}_appr_{mode}" for mode in ("peds", "bike") for approach in "nsew"]


def stage_tmc(con: duckdb.DuckDBPyConnection, raw_dir: Path, staged_dir: Path) -> Path:
    """Every TMC decade file, reshaped long: one row per count, 15-minute bin,
    approach, movement and mode. All modes are kept, zeros included."""
    selects = []
    for raw in latest_matching(raw_dir, TMC):
        relation = read_csv_sql(raw.path)
        require_columns(con, raw, relation, TMC_COUNT_COLUMNS + TMC_VOLUME_COLUMNS)
        described = con.execute(f"DESCRIBE SELECT * FROM {relation}").fetchall()
        # A new movement or mode column would otherwise be dropped silently.
        unexpected = [
            row[0]
            for row in described
            if "_appr_" in row[0] and row[0] not in TMC_VOLUME_COLUMNS
        ]
        if unexpected:
            raise BuildError(
                f"{raw.path} ({raw.source.name}) has unexpected volume column(s) "
                f"{', '.join(unexpected)}; the published layout may have changed."
            )
        columns = ", ".join(TMC_COUNT_COLUMNS + TMC_VOLUME_COLUMNS)
        selects.append(
            f"SELECT {columns}, {sql_string(raw.path.name)} AS source_file, "
            f"{provenance_sql(raw)} AS provenance FROM {relation}"
        )
    wide = " UNION ALL ".join(selects)
    out = staged_dir / "tmc.parquet"
    con.execute(f"""
        COPY (
            SELECT
                CAST(count_id AS BIGINT) AS count_id,
                CAST(count_date AS DATE) AS count_date,
                trim(location_name) AS location_name,
                CAST(centreline_type AS SMALLINT) AS centreline_type,
                CAST(centreline_id AS BIGINT) AS centreline_id,
                CAST(nullif(trim(px), '') AS INTEGER) AS px,
                ST_SetCRS(
                    ST_Point(CAST(longitude AS DOUBLE), CAST(latitude AS DOUBLE)),
                    'OGC:CRS84'
                ) AS location,
                CAST(start_time AS TIMESTAMP) AS bin_start,
                CAST(end_time AS TIMESTAMP) AS bin_end,
                upper(split_part(volume_column, '_', 1)) AS approach,
                CASE split_part(volume_column, '_', 4)
                    WHEN 'r' THEN 'right'
                    WHEN 't' THEN 'through'
                    WHEN 'l' THEN 'left'
                END AS movement,
                split_part(volume_column, '_', 3) AS mode,
                CAST(volume AS INTEGER) AS volume,
                source_file,
                provenance
            FROM (
                UNPIVOT ({wide})
                ON {", ".join(TMC_VOLUME_COLUMNS)}
                INTO NAME volume_column VALUE volume
            )
            -- No ORDER BY: sorting ~40M unpivoted rows runs out of memory.
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    return out


PHASE_EVENTS_COLUMNS = ["TCS", "PHASE", "LAST_UPDATED", "PHASE_STATUS_TEXT"]


def stage_phase_events(
    con: duckdb.DuckDBPyConnection, raw_dir: Path, staged_dir: Path
) -> Path:
    """Every archived Traffic Signal Timing snapshot, one row per phase status
    event, keyed by PX number (the feed's ``TCS``) and snapshot date.

    The event date is the Toronto local date of the event, which can be years
    before the snapshot date: the feed has been frozen since 2026-09-04 on one
    day of 2024 events (ADR-0014).
    """
    snapshots = downloads(raw_dir, SIGNAL_TIMING, TIMING_ZIP)
    if not snapshots:
        latest(raw_dir, SIGNAL_TIMING, TIMING_ZIP)  # raises the missing-file error
    out = staged_dir / "phase_events.parquet"
    with tempfile.TemporaryDirectory() as tmp:
        selects = []
        for raw in snapshots:
            with zipfile.ZipFile(raw.path) as archive:
                members = [n for n in archive.namelist() if n.endswith(".csv")]
                if len(members) != 1:
                    raise BuildError(
                        f"{raw.path} ({raw.source.name}) should hold one CSV, "
                        f"found {members}; the published layout may have changed."
                    )
                csv_path = Path(tmp) / f"{raw.download_date.isoformat()}.csv"
                csv_path.write_bytes(archive.read(members[0]))
            relation = read_csv_sql(csv_path)
            require_columns(con, raw, relation, PHASE_EVENTS_COLUMNS)
            selects.append(f"""
                SELECT
                    CAST(TCS AS INTEGER) AS px,
                    CAST(PHASE AS INTEGER) AS phase,
                    {none_text_as_null("PHASE_STATUS_TEXT")} AS phase_status,
                    timezone('UTC', CAST(LAST_UPDATED AS TIMESTAMPTZ))
                        AS event_time_utc,
                    CAST(timezone('America/Toronto', CAST(LAST_UPDATED AS TIMESTAMPTZ))
                        AS DATE) AS event_date,
                    DATE {sql_string(raw.download_date.isoformat())} AS snapshot_date,
                    {provenance_sql(raw)} AS provenance
                FROM {relation}
                """)
        con.execute(f"""
            COPY (
                {" UNION ALL ".join(selects)}
                ORDER BY snapshot_date, px, phase, event_time_utc
            ) TO {sql_string(out)} (FORMAT parquet)
            """)
    return out


CYCLING_NETWORK_COLUMNS = [
    "SEGMENT_ID",
    "INSTALLED",
    "UPGRADED",
    "STREET_NAME",
    "INFRA_LOWORDER",
    "INFRA_HIGHORDER",
    "CONVERTED",
    "geometry",
]


def published_blank_as_null(column: str) -> str:
    """The Cycling Network writes blank text as a space or ``<Null>``
    (HTML-escaped)."""
    return (
        f"CASE WHEN trim({column}) IN ('', '<Null>', '&lt;Null&gt;') THEN NULL "
        f"ELSE trim({column}) END"
    )


def stage_cycling_network(
    con: duckdb.DuckDBPyConnection, raw_dir: Path, staged_dir: Path
) -> Path | None:
    """The City's Cycling Network (issue #47), one row per bikeway segment:
    today's bikeways, each with the year it was installed and, where given,
    the year it was upgraded (``UPGRADED``) and the published ``CONVERTED``
    value (the year it went from shared to dedicated space, or a bare flag).

    Skipped, returning None, when the network isn't downloaded.
    """
    if not downloads(raw_dir, CYCLING_NETWORK, CYCLING_NETWORK_CSV):
        print("no Cycling Network downloaded: skipping staged/cycling_network")
        return None
    raw = latest(raw_dir, CYCLING_NETWORK, CYCLING_NETWORK_CSV)
    relation = read_csv_sql(raw.path)
    require_columns(con, raw, relation, CYCLING_NETWORK_COLUMNS)
    out = staged_dir / "cycling_network.parquet"
    con.execute(f"""
        COPY (
            SELECT
                CAST(SEGMENT_ID AS INTEGER) AS bikeway_id,
                {published_blank_as_null("STREET_NAME")} AS street_name,
                CAST({published_blank_as_null("INSTALLED")} AS INTEGER) AS installed,
                CAST({published_blank_as_null("UPGRADED")} AS INTEGER) AS upgraded,
                {published_blank_as_null("CONVERTED")} AS converted,
                {published_blank_as_null("INFRA_HIGHORDER")} AS infra_highorder,
                {published_blank_as_null("INFRA_LOWORDER")} AS infra_loworder,
                ST_SetCRS(ST_GeomFromGeoJSON(geometry), 'OGC:CRS84') AS geometry,
                {provenance_sql(raw)} AS provenance
            FROM {relation}
            ORDER BY bikeway_id
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    return out
