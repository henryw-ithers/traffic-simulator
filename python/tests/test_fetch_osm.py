"""Fetch downloads OpenStreetMap: the Geofabrik extract (#26).

The full-history extract is downloaded by hand (ADR-0016 amendment 1), so
``fetch`` never asks for it. No network: ``fetch`` takes injectable HTTP functions.
"""

from datetime import date
from pathlib import Path

from osm_fixtures import fake_download, fake_get
from traffic_sim.fetch import fetch

TODAY = date(2026, 12, 8)
EXTRACT = Path("geofabrik-ontario", "2026-12-08", "ontario-latest.osm.pbf")


def run_fetch(raw_dir: Path, force: bool = False, today: date = TODAY) -> None:
    fetch(raw_dir, force=force, today=today, get=fake_get, download=fake_download)


def test_fetch_saves_the_extract_and_never_the_history(tmp_path: Path) -> None:
    run_fetch(tmp_path)
    assert (tmp_path / EXTRACT).read_bytes() == (
        b"https://download.geofabrik.de/north-america/canada/ontario/"
        b"ontario-latest.osm.pbf"
    )
    assert not (tmp_path / "geofabrik-ontario-history").exists()


def test_fetch_skips_the_extract_already_downloaded_unless_forced(
    tmp_path: Path,
) -> None:
    later = date(2026, 12, 9)
    run_fetch(tmp_path)
    run_fetch(tmp_path, today=later)
    assert not (tmp_path / "geofabrik-ontario" / "2026-12-09").exists()
    run_fetch(tmp_path, force=True, today=later)
    assert (tmp_path / "geofabrik-ontario" / "2026-12-09").is_dir()
