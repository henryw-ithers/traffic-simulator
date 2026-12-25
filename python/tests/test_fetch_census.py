"""Fetch downloads Statistics Canada's census files (issue #45): each census's
Geographic Attribute File and dissemination block boundary file.

No network: ``fetch`` takes injectable HTTP functions. Statistics Canada's
servers have refused automated downloads (HTTP 403); fetch then says which
files to download by hand and where to put them, and carries on.
"""

import urllib.error
from datetime import date
from pathlib import Path

import pytest

from osm_fixtures import fake_download, fake_get
from traffic_sim.fetch import fetch

TODAY = date(2026, 12, 14)
FOLDER = Path("statcan-census", "2026-12-14")
FILES = [
    "2011_92-151_XBB_xlsx.zip",
    "2016_92-151_XBB_csv.zip",
    "2021_92-151_X.zip",
    "gdb_000a11a_e.zip",
    "ldb_000a16a_e.zip",
    "ldb_000a21a_e.zip",
]


def run_fetch(raw_dir: Path, force: bool = False, today: date = TODAY, download=None):
    fetch(
        raw_dir,
        force=force,
        today=today,
        get=fake_get,
        download=download or fake_download,
    )


def test_fetch_saves_each_census_file_dated(tmp_path: Path) -> None:
    run_fetch(tmp_path)
    assert sorted(p.name for p in (tmp_path / FOLDER).iterdir()) == FILES
    assert (tmp_path / FOLDER / "ldb_000a16a_e.zip").read_bytes() == (
        b"https://www12.statcan.gc.ca/census-recensement/2011/geo/bound-limit/"
        b"files-fichiers/2016/ldb_000a16a_e.zip"
    )


def test_fetch_skips_census_files_already_downloaded_unless_forced(
    tmp_path: Path,
) -> None:
    later = date(2026, 12, 15)
    run_fetch(tmp_path)
    run_fetch(tmp_path, today=later)
    assert not (tmp_path / "statcan-census" / "2026-12-15").exists()
    run_fetch(tmp_path, force=True, today=later)
    assert (tmp_path / "statcan-census" / "2026-12-15").is_dir()


def test_a_refused_census_download_says_what_to_fetch_by_hand(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def refusing(url: str, dest: Path) -> None:
        if "statcan.gc.ca" in url:
            raise urllib.error.HTTPError(url, 403, "Forbidden", None, None)
        fake_download(url, dest)

    run_fetch(tmp_path, download=refusing)
    out = capsys.readouterr().out
    assert not (tmp_path / FOLDER).exists()
    assert "download by hand" in out
    for name in FILES:
        assert name in out
    assert str(tmp_path / FOLDER / "gdb_000a11a_e.zip") in out
    # The other sources still downloaded.
    assert (tmp_path / "geofabrik-ontario" / "2026-12-14").is_dir()
