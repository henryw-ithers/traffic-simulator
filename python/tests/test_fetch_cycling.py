"""Fetch downloads the City's Cycling Network (issue #47).

No network: ``fetch`` takes injectable HTTP functions.
"""

from datetime import date
from pathlib import Path

from osm_fixtures import fake_download, fake_get
from traffic_sim.fetch import fetch

DATA_SOURCES = Path(__file__).resolve().parents[2] / "docs" / "data-sources.md"


def run_fetch(raw_dir: Path, force: bool = False, today: date = date(2026, 12, 14)):
    fetch(raw_dir, force=force, today=today, get=fake_get, download=fake_download)


def test_fetch_saves_the_cycling_network_as_a_dated_download(tmp_path: Path) -> None:
    run_fetch(tmp_path)
    path = tmp_path / "cycling-network" / "2026-12-14" / "cycling-network-4326.csv"
    # The file resource, resolved through CKAN: the 4326 CSV's resource ID.
    assert path.read_bytes() == b"contents of /264ec41d-7a88-4953-9675-0bfc7a527496"


def test_fetch_skips_the_cycling_network_once_downloaded_unless_forced(
    tmp_path: Path,
) -> None:
    run_fetch(tmp_path)
    run_fetch(tmp_path, today=date(2026, 12, 15))
    assert not (tmp_path / "cycling-network" / "2026-12-15").exists()
    run_fetch(tmp_path, force=True, today=date(2026, 12, 15))
    assert (tmp_path / "cycling-network" / "2026-12-15").is_dir()


def test_the_cycling_network_licence_is_recorded() -> None:
    licences = DATA_SOURCES.read_text(encoding="utf-8").split("## Licences")[1]
    licences = licences.split("\n## ")[0]
    [row] = [line for line in licences.splitlines() if "Cycling Network" in line]
    assert "Open Government Licence – Toronto" in row
