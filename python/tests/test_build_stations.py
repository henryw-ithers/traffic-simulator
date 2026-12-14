"""Build seam tests for the rapid-transit station list (#26).

Stations come from the TTC GTFS (the stops that Line routes call at, platforms
averaged); opening and closing dates, and stations the GTFS no longer has,
come from the reference file of station dates.
"""

from datetime import date
from pathlib import Path

import pytest

from centreline_fixtures import write_centreline
from gtfs_fixtures import write_gtfs
from osm_fixtures import write_extract
from test_build_signals import query, signal_row, study_area, write_signals
from timing_fixtures import write_timing_fixture
from tmc_fixtures import write_tmc_fixture
from traffic_sim.pipeline import build
from traffic_sim.raw import BuildError

__all__ = ["study_area"]

STOPS = [
    ("1", "Bloor Station - Northbound Platform", -79.3856, 43.6704),
    ("1", "Bloor Station - Southbound Platform", -79.3858, 43.6706),
    ("1", "Union Station - Northbound Platform Towards Finch", -79.3805, 43.6453),
    ("1", "York University - Southbound Platform", -79.4999, 43.7741),
    ("2", "Bloor-Yonge Station - Eastbound Platform", -79.3860, 43.6710),
    ("5", "Kennedy Station LRT Platform", -79.2645, 43.7328),
    ("504", "King St West at Spadina Ave", -79.3955, 43.6455),  # a streetcar stop
]
DATES = """line,station,opened,closed,longitude,latitude,source
1,York University,2017-12-17,,,,https://en.wikipedia.org/wiki/York_University_station (accessed 2026-12-05)
5,Kennedy,2026-02-08,,,,https://en.wikipedia.org/wiki/Line_5_Eglinton (accessed 2026-12-05)
3,McCowan,1985-03-24,2023-07-24,-79.2517,43.7749,https://en.wikipedia.org/wiki/McCowan_station (accessed 2026-12-05)
"""  # noqa: E501


def run_build(tmp_path: Path, study_area: Path, dates: str) -> Path:
    raw_dir = tmp_path / "raw"
    write_signals(raw_dir, [signal_row("0002", -79.37, 43.65, "TransSuite", "SA1")])
    write_centreline(raw_dir)
    write_tmc_fixture(raw_dir)
    write_timing_fixture(raw_dir)
    write_extract(raw_dir)
    write_gtfs(raw_dir, STOPS)
    station_dates = tmp_path / "station_dates.csv"
    station_dates.write_text(dates)
    build(raw_dir, tmp_path / "out", study_area=study_area, station_dates=station_dates)
    return tmp_path / "out" / "marts" / "rapid_transit_stations.parquet"


def test_stations_come_from_the_gtfs_with_dates_from_the_reference_file(
    tmp_path: Path, study_area: Path
) -> None:
    mart = run_build(tmp_path, study_area, DATES)
    rows = query(f"""
        SELECT line, station, round(longitude, 4), round(latitude, 4), opened, closed
        FROM '{mart}' ORDER BY line, station
        """)
    assert rows == [
        (1, "Bloor", -79.3857, 43.6705, None, None),
        (1, "Union", -79.3805, 43.6453, None, None),
        (1, "York University", -79.4999, 43.7741, date(2017, 12, 17), None),
        (2, "Bloor-Yonge", -79.386, 43.671, None, None),
        (3, "McCowan", -79.2517, 43.7749, date(1985, 3, 24), date(2023, 7, 24)),
        (5, "Kennedy", -79.2645, 43.7328, date(2026, 2, 8), None),
    ]
    [(provenance,)] = query(f"SELECT DISTINCT provenance FROM '{mart}'")
    assert provenance == [
        {"dataset": "ttc-routes-and-schedules", "download_date": date(2026, 12, 8)}
    ]


def test_a_dated_station_missing_from_the_gtfs_fails_the_build(
    tmp_path: Path, study_area: Path
) -> None:
    # Renamed in the GTFS, say: its dates would otherwise be lost silently.
    dates = DATES + "2,Bloor-Yonge-Renamed,1966-02-26,,,,a source\n"
    with pytest.raises(BuildError, match="Bloor-Yonge-Renamed"):
        run_build(tmp_path, study_area, dates)
