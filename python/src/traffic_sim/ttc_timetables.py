"""Archived TTC timetables (issue #46): fetching them and the TTC trips marts.

``reference/ttc_gtfs_archive.csv`` lists the archived TTC GTFS feeds:
GTFS Data Exchange's S3 bucket (2009 to 2016), the Wayback Machine's captures
of the City's download URLs (2015 on) and of TransitFeeds' copies (2020).
``fetch_archive`` downloads each once into ``<raw_dir>/ttc-gtfs-archive/``.
"""

from __future__ import annotations

import csv
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from importlib.resources import files

from traffic_sim.raw import Resource, Source, download_folder, downloads

# pipeline.REFERENCE_DIR; pipeline imports this module, so it is spelled out.
ARCHIVE_FILE = Path(str(files("traffic_sim") / "reference" / "ttc_gtfs_archive.csv"))
"""The archived feeds: ``filename, url, archive, archived_on, source``."""

TTC_GTFS_ARCHIVE = Source("ttc-gtfs-archive", ())


@dataclass(frozen=True)
class ArchivedFeed:
    filename: str
    url: str
    archive: str
    archived_on: date


def archived_feeds(path: Path | None = None) -> list[ArchivedFeed]:
    """The archive list (default: ``ARCHIVE_FILE``, looked up at call time so
    tests can point it at a fixture)."""
    with Path(path or ARCHIVE_FILE).open(newline="", encoding="utf-8") as handle:
        return [
            ArchivedFeed(
                row["filename"],
                row["url"],
                row["archive"],
                date.fromisoformat(row["archived_on"]),
            )
            for row in csv.DictReader(handle)
        ]


def is_gtfs_zip(path: Path) -> bool:
    """A whole zip with ``stop_times.txt``: the Wayback Machine cut some
    captures off at 1 MB."""
    if not zipfile.is_zipfile(path):
        return False
    with zipfile.ZipFile(path) as archive:
        return "stop_times.txt" in archive.namelist()


def fetch_archive(
    raw_dir: Path, today: date, download: Callable[[str, Path], None]
) -> list[str]:
    """Download each archived feed not yet on disk; an archived copy never
    changes, so one already downloaded is skipped even when forced. A download
    that fails or isn't a whole GTFS zip is not saved. Returns the failures'
    file names."""
    failed = []
    for feed in archived_feeds():
        if downloads(raw_dir, TTC_GTFS_ARCHIVE, Resource(feed.filename, "")):
            continue
        partial = raw_dir / TTC_GTFS_ARCHIVE.name / f"{feed.filename}.partial"
        partial.parent.mkdir(parents=True, exist_ok=True)
        print(f"fetching {feed.url} ...")
        try:
            download(feed.url, partial)
        except OSError as error:
            print(f"failed: {feed.url}: {error}")
        if partial.is_file() and is_gtfs_zip(partial):
            dest = download_folder(raw_dir, TTC_GTFS_ARCHIVE, today) / feed.filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            partial.replace(dest)
            print(f"wrote {dest} ({dest.stat().st_size:,} bytes)")
        else:
            partial.unlink(missing_ok=True)
            failed.append(feed.filename)
    if failed:
        print(
            f"{len(failed)} archived TTC timetable(s) didn't download as whole "
            f"GTFS zips; rerun fetch to retry: {', '.join(failed)}"
        )
    return failed
