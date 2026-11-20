"""The staged stage (ADR-0010): one typed Parquet table per source dataset.

Each transform reads the latest raw download of its source, checks the
published columns it relies on are present, and writes
``<staged_dir>/<table>.parquet`` with a ``provenance`` column.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from traffic_sim.raw import SIGNALS_CSV, TRAFFIC_SIGNALS, BuildError, RawFile, latest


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


def text(column: str) -> str:
    """The portal writes null text as the string 'None'."""
    return f"nullif(trim({column}), 'None')"


SIGNALS_COLUMNS = [
    "PX",
    "MAIN_STREET",
    "MIDBLOCK_ROUTE",
    "SIDE1_STREET",
    "SIDE2_STREET",
    "SIGNALSYSTEM",
    "CONTROL_MODE",
    "GEO_ID",
    "NODE_ID",
    "geometry",
]


def stage_signals(con: duckdb.DuckDBPyConnection, raw_dir: Path, staged_dir: Path) -> Path:
    """Traffic Signals Tabular, one row per signal, keyed by PX number."""
    raw = latest(raw_dir, TRAFFIC_SIGNALS, SIGNALS_CSV)
    relation = read_csv_sql(raw.path)
    require_columns(con, raw, relation, SIGNALS_COLUMNS)
    out = staged_dir / "signals.parquet"
    con.execute(
        f"""
        COPY (
            SELECT
                CAST(PX AS INTEGER) AS px,
                {text("MAIN_STREET")} AS main_street,
                {text("SIDE1_STREET")} AS side1_street,
                {text("SIDE2_STREET")} AS side2_street,
                {text("MIDBLOCK_ROUTE")} AS midblock_route,
                CAST(NODE_ID AS BIGINT) AS centreline_intersection_id,
                CAST(GEO_ID AS BIGINT) AS centreline_segment_id,
                {text("SIGNALSYSTEM")} AS signal_system,
                {text("CONTROL_MODE")} AS control_mode,
                ST_SetCRS(
                    ST_PointOnSurface(ST_GeomFromGeoJSON(geometry)), 'OGC:CRS84'
                ) AS location,
                {provenance_sql(raw)} AS provenance
            FROM {relation}
            ORDER BY px
        ) TO {sql_string(out)} (FORMAT parquet)
        """
    )
    return out
