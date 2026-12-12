"""Fetch downloads OpenStreetMap: the Geofabrik extract (#26) and its January 1
snapshots (#30, ADR-0016 amendment 2).

No network: ``fetch`` takes injectable HTTP functions.
"""

from datetime import date
from pathlib import Path

from osm_fixtures import fake_download, fake_get
from traffic_sim.fetch import fetch

TODAY = date(2026, 12, 8)
EXTRACT = Path("geofabrik-ontario", "2026-12-08", "ontario-latest.osm.pbf")


def run_fetch(raw_dir: Path, force: bool = False, today: date = TODAY) -> None:
    fetch(raw_dir, force=force, today=today, get=fake_get, download=fake_download)


def test_fetch_saves_the_extract(tmp_path: Path) -> None:
    run_fetch(tmp_path)
    assert (tmp_path / EXTRACT).read_bytes() == (
        b"https://download.geofabrik.de/north-america/canada/ontario/"
        b"ontario-latest.osm.pbf"
    )


def test_fetch_saves_each_january_snapshot_from_2014_once(tmp_path: Path) -> None:
    run_fetch(tmp_path)
    folder = tmp_path / "geofabrik-ontario-snapshots" / "2026-12-08"
    names = sorted(path.name for path in folder.iterdir())
    assert names == [f"ontario-{yy}0101.osm.pbf" for yy in range(14, 27)]
    assert (folder / "ontario-140101.osm.pbf").read_bytes() == (
        b"https://download.geofabrik.de/north-america/canada/ontario/"
        b"ontario-140101.osm.pbf"
    )
    # A snapshot never changes: not fetched again, even when forced. Next
    # year's is new.
    run_fetch(tmp_path, force=True, today=date(2027, 1, 5))
    later = tmp_path / "geofabrik-ontario-snapshots" / "2027-01-05"
    assert [path.name for path in later.iterdir()] == ["ontario-270101.osm.pbf"]


def test_fetch_skips_the_extract_already_downloaded_unless_forced(
    tmp_path: Path,
) -> None:
    later = date(2026, 12, 9)
    run_fetch(tmp_path)
    run_fetch(tmp_path, today=later)
    assert not (tmp_path / "geofabrik-ontario" / "2026-12-09").exists()
    run_fetch(tmp_path, force=True, today=later)
    assert (tmp_path / "geofabrik-ontario" / "2026-12-09").is_dir()
