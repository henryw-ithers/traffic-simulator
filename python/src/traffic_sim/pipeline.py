"""Build the staged and mart tables from raw downloads (ADR-0010).

``build`` is the pipeline's main test seam: give it a raw directory and an
output directory, then read the Parquet tables it writes.
"""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

import duckdb

from traffic_sim.marts import (
    build_centreline_intersections_mart,
    build_count_locations_marts,
    build_signals_mart,
    build_turning_volumes_marts,
)
from traffic_sim.raw import BuildError
from traffic_sim.staging import (
    stage_centreline_intersections,
    stage_centreline_segments,
    stage_phase_events,
    stage_signals,
    stage_tmc,
)

__all__ = ["BuildError", "STUDY_AREA_FILE", "build", "connect"]

STUDY_AREA_FILE = Path(str(files("traffic_sim") / "reference" / "study_area.geojson"))


def connect() -> duckdb.DuckDBPyConnection:
    """An in-memory DuckDB connection with the spatial extension loaded.

    The extension is downloaded on first use and cached under ``~/.duckdb``.
    """
    con = duckdb.connect()
    con.execute("INSTALL spatial")
    con.execute("LOAD spatial")
    # DuckDB 2.0 errors in ST_Transform without this; lon/lat order throughout.
    con.execute("SET geometry_always_xy = true")
    return con


def build(raw_dir: Path, out_dir: Path, study_area: Path = STUDY_AREA_FILE) -> None:
    """Write ``out_dir/staged/*.parquet`` and ``out_dir/marts/*.parquet``.

    Raises BuildError if a raw file is missing or lacks an expected column.
    """
    raw_dir, out_dir, study_area = Path(raw_dir), Path(out_dir), Path(study_area)
    staged_dir = out_dir / "staged"
    marts_dir = out_dir / "marts"
    staged_dir.mkdir(parents=True, exist_ok=True)
    marts_dir.mkdir(parents=True, exist_ok=True)
    with connect() as con:
        stage_signals(con, raw_dir, staged_dir)
        stage_centreline_segments(con, raw_dir, staged_dir)
        stage_centreline_intersections(con, raw_dir, staged_dir)
        build_centreline_intersections_mart(con, staged_dir, marts_dir, study_area)
        build_signals_mart(con, staged_dir, marts_dir, study_area)
        stage_tmc(con, raw_dir, staged_dir)
        build_count_locations_marts(con, staged_dir, marts_dir, study_area)
        build_turning_volumes_marts(con, staged_dir, marts_dir, study_area)
        stage_phase_events(con, raw_dir, staged_dir)
