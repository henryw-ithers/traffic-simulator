"""Build seam tests for Traffic Signals Tabular (issue #2).

Fixtures are hand-made raw files that mirror the City's published column
layout. Tests call ``build`` and read the output Parquet back through DuckDB.
"""

import csv
import json
from datetime import date
from pathlib import Path

import duckdb
import pytest

from centreline_fixtures import write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from timing_fixtures import write_timing_fixture
from tmc_fixtures import write_tmc_fixture
from traffic_sim.pipeline import build
from traffic_sim.raw import BuildError

SIGNALS_HEADER = (
    "_id,PX,MAIN_STREET,MIDBLOCK_ROUTE,SIDE1_STREET,SIDE2_STREET,PRIVATE_ACCESS,"
    "ADDITIONAL_INFO,ACTIVATIONDATE,SIGNALSYSTEM,NON_SYSTEM,CONTROL_MODE,"
    "PEDWALKSPEED,APS_OPERATION,NUMBEROFAPPROACHES,OBJECTID,GEO_ID,NODE_ID,"
    "AUDIBLEPEDSIGNAL,TRANSIT_PREEMPT,FIRE_PREEMPT,RAIL_PREEMPT,MI_PRINX,"
    "BICYCLE_SIGNAL,UPS,LED_BLANKOUT_SIGN,LPI_NORTH_IMPLEMENTATION_DATE,"
    "LPI_SOUTH_IMPLEMENTATION_DATE,LPI_EAST_IMPLEMENTATION_DATE,"
    "LPI_WEST_IMPLEMENTATION_DATE,LPI_COMMENT,geometry"
).split(",")

DOWNLOAD_DATE = "2026-11-20"

# A small square Study Area for the fixture: lon -79.40..-79.30, lat 43.60..43.70.
STUDY_AREA = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {"name": "Test Study Area"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [
                        [-79.40, 43.60],
                        [-79.30, 43.60],
                        [-79.30, 43.70],
                        [-79.40, 43.70],
                        [-79.40, 43.60],
                    ]
                ],
            },
        }
    ],
}


def signal_row(
    px: str,
    lon: float,
    lat: float,
    system: str,
    mode: str,
    comment: str = "None",
    node_id: str = "13466793",
) -> dict[str, str]:
    """One raw row, with Toronto Open Data's text 'None' for null text fields."""
    row = {column: "" for column in SIGNALS_HEADER}
    row.update(
        {
            "_id": str(int(px)),
            "PX": px,
            "MAIN_STREET": "JARVIS ST",
            "MIDBLOCK_ROUTE": "None",
            "SIDE1_STREET": "FRONT ST E",
            "SIDE2_STREET": "None",
            "ACTIVATIONDATE": "1948-11-15T00:00:00",
            "SIGNALSYSTEM": system,
            "NON_SYSTEM": "None",
            "CONTROL_MODE": mode,
            "GEO_ID": "11075761",
            "NODE_ID": node_id,
            "LPI_COMMENT": comment,
            "geometry": json.dumps({"coordinates": [[lon, lat]], "type": "MultiPoint"}),
        }
    )
    return row


FIXTURE_SIGNALS = [
    # Inside the fixture Study Area; actuated, on TransSuite.
    signal_row("0002", -79.37, 43.65, "TransSuite", "SA1"),
    # Inside; adaptive. The comment has an embedded newline, as real rows do.
    signal_row("0450", -79.35, 43.69, "SCOOT", "FT", comment="LPI on\nall legs"),
    # Outside; text nulls published as 'None'.
    signal_row("3000", -79.50, 43.75, "None", "None"),
]


def write_signals(
    raw_dir: Path, rows: list[dict[str, str]], header: list[str] = SIGNALS_HEADER
) -> Path:
    folder = raw_dir / "traffic-signals-tabular" / DOWNLOAD_DATE
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "traffic_signals_4326.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


@pytest.fixture
def study_area(tmp_path: Path) -> Path:
    path = tmp_path / "study_area.geojson"
    path.write_text(json.dumps(STUDY_AREA))
    return path


@pytest.fixture
def built(tmp_path: Path, study_area: Path) -> Path:
    raw_dir = tmp_path / "raw"
    write_signals(raw_dir, FIXTURE_SIGNALS)
    write_centreline(raw_dir)
    write_tmc_fixture(raw_dir)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir)
    out_dir = tmp_path / "out"
    build(raw_dir, out_dir, study_area=study_area)
    return out_dir


def query(sql: str) -> list[tuple]:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    return con.execute(sql).fetchall()


def test_staged_signals_are_typed(built: Path) -> None:
    rows = query(f"""
        SELECT px, signal_system, control_mode,
               round(ST_X(location), 2), round(ST_Y(location), 2)
        FROM '{built / "staged" / "signals.parquet"}'
        ORDER BY px
        """)
    assert rows == [
        (2, "TransSuite", "SA1", -79.37, 43.65),
        (450, "SCOOT", "FT", -79.35, 43.69),
        (3000, None, None, -79.5, 43.75),
    ]


def test_signals_mart_flags_study_area(built: Path) -> None:
    rows = query(f"""
        SELECT px, in_study_area
        FROM '{built / "marts" / "signals.parquet"}'
        ORDER BY px
        """)
    assert rows == [(2, True), (450, True), (3000, False)]


def test_signals_mart_flags_adaptive_signal_systems(built: Path) -> None:
    # SCOOT is adaptive, TransSuite isn't, and SIGNALSYSTEM 'None' is unknown.
    rows = query(f"""
        SELECT px, adaptive
        FROM '{built / "marts" / "signals.parquet"}'
        ORDER BY px
        """)
    assert rows == [(2, False), (450, True), (3000, None)]


@pytest.mark.parametrize(
    ("table", "datasets"),
    [
        ("staged", ["traffic-signals-tabular"]),
        # The mart matches signals to Centreline intersections.
        ("marts", ["intersection-file-city-of-toronto", "traffic-signals-tabular"]),
    ],
)
def test_tables_record_provenance(built: Path, table: str, datasets: list) -> None:
    rows = query(f"""
        SELECT DISTINCT unnest(provenance, recursive := true) AS p
        FROM '{built / table / "signals.parquet"}'
        ORDER BY ALL
        """)
    assert rows == [(dataset, date(2026, 11, 20)) for dataset in datasets]


def test_default_study_area_is_the_committed_file(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    write_signals(
        raw_dir,
        [
            signal_row("0101", -79.3863, 43.6709, "TransSuite", "SA2"),  # Yonge/Bloor
            signal_row("0124", -79.4205, 43.7981, "SCATS", "SA2"),  # Yonge/Steeles
            signal_row("0200", -79.5400, 43.6400, "TransSuite", "FT"),  # Etobicoke
        ],
    )
    write_centreline(raw_dir)
    write_tmc_fixture(raw_dir)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir)
    build(raw_dir, tmp_path / "out")
    rows = query(f"""
        SELECT px, in_study_area
        FROM '{tmp_path / "out" / "marts" / "signals.parquet"}'
        ORDER BY px
        """)
    assert rows == [(101, True), (124, False), (200, False)]


def test_missing_raw_file_fails_clearly(tmp_path: Path, study_area: Path) -> None:
    with pytest.raises(BuildError, match="traffic-signals-tabular"):
        build(tmp_path / "raw", tmp_path / "out", study_area=study_area)


def test_missing_column_fails_clearly(tmp_path: Path, study_area: Path) -> None:
    raw_dir = tmp_path / "raw"
    header = [column for column in SIGNALS_HEADER if column != "CONTROL_MODE"]
    write_signals(raw_dir, FIXTURE_SIGNALS, header=header)
    with pytest.raises(BuildError, match="CONTROL_MODE"):
        build(raw_dir, tmp_path / "out", study_area=study_area)
