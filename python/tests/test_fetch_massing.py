"""Fetch downloads the City's 3D Massing yearly shapefiles (issue #44).

No network: ``fetch`` takes injectable HTTP functions.
"""

from datetime import date
from pathlib import Path

from osm_fixtures import fake_download, fake_get
from traffic_sim.fetch import fetch

TODAY = date(2026, 12, 14)
# No 2024: the City published none. Not 2026: published after the latest count.
YEARS = [2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2025]


def run_fetch(raw_dir: Path, force: bool = False, today: date = TODAY) -> None:
    fetch(raw_dir, force=force, today=today, get=fake_get, download=fake_download)


def test_fetch_saves_each_yearly_massing_shapefile_with_its_download_date(
    tmp_path: Path,
) -> None:
    run_fetch(tmp_path)
    folder = tmp_path / "3d-massing" / "2026-12-14"
    assert sorted(path.name for path in folder.iterdir()) == [
        f"3DMassingShapefile_{year}_WGS84.zip" for year in YEARS
    ]
    # Each comes from its own CKAN resource (2016's here).
    assert (folder / "3DMassingShapefile_2016_WGS84.zip").read_bytes() == (
        b"contents of /18cd7933-a44a-454b-92f1-73384661b61b"
    )


def test_fetch_skips_massing_already_downloaded_unless_forced(tmp_path: Path) -> None:
    run_fetch(tmp_path)
    run_fetch(tmp_path, today=date(2026, 12, 15))
    assert not (tmp_path / "3d-massing" / "2026-12-15").exists()
    run_fetch(tmp_path, force=True, today=date(2026, 12, 15))
    assert len(list((tmp_path / "3d-massing" / "2026-12-15").iterdir())) == 9
