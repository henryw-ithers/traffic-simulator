"""Build the staged and mart tables from raw downloads (ADR-0010).

``build`` is the pipeline's main test seam: give it a raw directory and an
output directory, then read the Parquet tables it writes.
"""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

import duckdb

from traffic_sim.businesses import stage_osm_businesses
from traffic_sim.census import stage_census_blocks
from traffic_sim.layout_history import load_layout_history
from traffic_sim.marts import (
    add_screening_fields,
    build_centreline_intersections_mart,
    build_count_locations_marts,
    build_rapid_transit_stations_mart,
    build_signals_mart,
    build_turning_volumes_marts,
)
from traffic_sim.massing import stage_massing
from traffic_sim.midblock import stage_midblock_volumes
from traffic_sim.osm import stage_osm, stage_osm_history
from traffic_sim.staging import (
    stage_centreline_intersections,
    stage_centreline_segments,
    stage_cycling_network,
    stage_phase_events,
    stage_signals,
    stage_tmc,
)
from traffic_sim.ttc_timetables import build_ttc_marts
from traffic_sim.weather import build_weather

__all__ = ["LAYOUT_HISTORY_FILE", "STUDY_AREA_FILE", "build", "connect"]

REFERENCE_DIR = Path(str(files("traffic_sim") / "reference"))
STUDY_AREA_FILE = REFERENCE_DIR / "study_area.geojson"
LAYOUT_HISTORY_FILE = REFERENCE_DIR / "layout_history.yaml"
STATION_DATES_FILE = REFERENCE_DIR / "rapid_transit_station_dates.csv"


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


def build(
    raw_dir: Path,
    out_dir: Path,
    study_area: Path = STUDY_AREA_FILE,
    layout_history: Path | None = None,
    station_dates: Path | None = None,
) -> None:
    """Write ``out_dir/staged/*.parquet`` and ``out_dir/marts/*.parquet``.

    ``layout_history`` defaults to ``LAYOUT_HISTORY_FILE`` and ``station_dates``
    to ``STATION_DATES_FILE``. Raises BuildError if
    a raw file is missing or lacks an expected column, or if the layout history
    is invalid.
    """
    raw_dir, out_dir, study_area = Path(raw_dir), Path(out_dir), Path(study_area)
    # Looked up at call time so tests can point the default at a fixture file.
    events = load_layout_history(Path(layout_history or LAYOUT_HISTORY_FILE))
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
        build_turning_volumes_marts(con, staged_dir, marts_dir, study_area, events)
        add_screening_fields(con, marts_dir)
        stage_phase_events(con, raw_dir, staged_dir)
        stage_osm(con, raw_dir, staged_dir, study_area)
        stage_osm_history(con, raw_dir, staged_dir, study_area)
        stage_massing(con, raw_dir, staged_dir)
        stage_osm_businesses(con, raw_dir, staged_dir, marts_dir)
        build_rapid_transit_stations_mart(
            con, raw_dir, marts_dir, Path(station_dates or STATION_DATES_FILE)
        )
        build_ttc_marts(con, raw_dir, marts_dir)
        stage_census_blocks(con, raw_dir, staged_dir, study_area)
        stage_cycling_network(con, raw_dir, staged_dir)
        stage_midblock_volumes(con, raw_dir, staged_dir)
        build_weather(con, raw_dir, staged_dir, marts_dir)
