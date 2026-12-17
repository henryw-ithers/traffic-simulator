"""Fetch downloads the archived TTC GTFS timetables (issue #46).

No network: ``fetch`` takes injectable HTTP functions, and the archive list is
a small fixture file.
"""

import io
import zipfile
from datetime import date
from pathlib import Path

import pytest

import traffic_sim.ttc_timetables
from osm_fixtures import fake_download, fake_get
from traffic_sim.fetch import fetch

TODAY = date(2026, 12, 14)
DOCS = Path(__file__).resolve().parents[2] / "docs" / "data-sources.md"

ARCHIVE = (
    "filename,url,archive,archived_on,source\n"
    "gtfs-data-exchange_ttc_20120104_0145.zip,"
    "http://gtfs.s3.amazonaws.com/ttc_20120104_0145.zip,gtfs-data-exchange,"
    "2012-01-04,fixture\n"
    "transitfeeds_20160403.zip,https://web.archive.org/web/1id_/cut-off.zip,"
    "transitfeeds,2016-04-03,fixture\n"
)


def gtfs_zip() -> bytes:
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        # A fixed time, so every call gives the same bytes.
        stamp = zipfile.ZipInfo("stop_times.txt", date_time=(2012, 1, 4, 1, 45, 0))
        archive.writestr(stamp, "trip_id\n")
    return payload.getvalue()


def download(url: str, dest: Path) -> None:
    """The Data Exchange file is a whole GTFS zip; the Wayback copy is cut off,
    as the Wayback Machine's 2019 captures of TransitFeeds are."""
    if "gtfs.s3.amazonaws.com" in url:
        dest.write_bytes(gtfs_zip())
    elif url.endswith("cut-off.zip"):
        dest.write_bytes(gtfs_zip()[:20])
    else:
        fake_download(url, dest)


@pytest.fixture(autouse=True)
def archive_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "ttc_gtfs_archive.csv"
    path.write_text(ARCHIVE)
    monkeypatch.setattr(traffic_sim.ttc_timetables, "ARCHIVE_FILE", path)


def run_fetch(raw_dir: Path, force: bool = False, today: date = TODAY) -> None:
    fetch(raw_dir, force=force, today=today, get=fake_get, download=download)


def test_fetch_saves_each_archived_timetable_under_its_download_date(
    tmp_path: Path,
) -> None:
    raw = tmp_path / "raw"
    run_fetch(raw)
    path = (
        raw / "ttc-gtfs-archive" / "2026-12-14"
        / "gtfs-data-exchange_ttc_20120104_0145.zip"
    )  # fmt: skip
    assert path.read_bytes() == gtfs_zip()


def test_a_download_that_isnt_a_whole_gtfs_zip_is_not_saved(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    run_fetch(raw)
    folder = raw / "ttc-gtfs-archive" / "2026-12-14"
    assert sorted(path.name for path in folder.iterdir()) == [
        "gtfs-data-exchange_ttc_20120104_0145.zip"
    ]


def test_an_archived_timetable_already_downloaded_is_skipped_even_when_forced(
    tmp_path: Path,
) -> None:
    # An archived copy never changes, like the OSM January 1 snapshots.
    raw = tmp_path / "raw"
    run_fetch(raw)
    run_fetch(raw, force=True, today=date(2026, 12, 15))
    assert not (raw / "ttc-gtfs-archive" / "2026-12-15").exists()


def test_the_archives_licences_are_recorded() -> None:
    text = DOCS.read_text(encoding="utf-8")
    for archive in ["GTFS Data Exchange", "TransitFeeds", "Wayback Machine"]:
        assert archive in text.split("## Licences")[1].split("\n## ")[0]
