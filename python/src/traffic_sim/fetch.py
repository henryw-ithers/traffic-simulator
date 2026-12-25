"""The fetch command: download raw files from Toronto Open Data (ADR-0010).

Each resource is saved exactly as published at
``<raw_dir>/<source>/<today>/<filename>``. A resource already downloaded on
any date is skipped unless ``force`` is set, so re-running doesn't hit the
City's servers needlessly.

Traffic Signal Timing is the exception: it is downloaded on every run, and a
new dated snapshot is saved only when its content hash differs from the latest
one on disk. Every check is appended to ``<raw_dir>/<source>/checks.csv``.

OpenStreetMap (ADR-0016) follows the skip-unless-forced rule: Geofabrik's
Ontario extract. Its January 1 snapshots (amendment 2), from 2014 to this year,
never change, so each is downloaded once, even with ``force``. So do the
archived TTC timetables (issue #46, ``ttc_timetables``).

Statistics Canada's census files (issue #45) follow the skip-unless-forced
rule too. Its servers have refused automated downloads, so a refused file is
reported with its URL and the path to save it at by hand, and the rest of the
fetch carries on.

Environment and Climate Change Canada's climate data (#48) is one small CSV per
station-month or station-year, fetched one at a time with a pause between
requests. A file is skipped once downloaded after its period ended, unless
``force`` is set; one downloaded while its period was still running is fetched
again.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import date
from pathlib import Path

from traffic_sim.raw import (
    CENSUSES,
    CLIMATE_RECORDS,
    CLIMATE_URL,
    FIRST_SNAPSHOT_YEAR,
    GEOFABRIK,
    GEOFABRIK_SNAPSHOT_URL,
    GEOFABRIK_URL,
    ONTARIO_PBF,
    SIGNAL_TIMING,
    SIGNAL_TIMING_CHECKS,
    SNAPSHOTS,
    SOURCES,
    STATCAN_CENSUS,
    TIMING_ZIP,
    BuildError,
    ClimatePeriod,
    Resource,
    Source,
    climate_periods,
    download_folder,
    downloads,
    snapshot,
)
from traffic_sim.ttc_timetables import fetch_archive

CKAN_BASE = "https://ckan0.cf.opendata.inter.prod-toronto.ca"

HttpGet = Callable[[str], bytes]
HttpDownload = Callable[[str, Path], None]

RESUMES = 10
"""How often ``http_get`` picks up a download the server cut short."""

PAUSE_SECONDS = 1.0
"""The pause between climate requests, to download politely (tests set 0)."""


def http_get(url: str) -> bytes:
    """The whole body, resumed where the server cut it short: the City's does
    so on the largest midblock file (#56)."""
    body = b""
    for _ in range(RESUMES):
        # The climate site answers Python's default User-Agent with a web page.
        headers = {"User-Agent": "traffic-sim"}
        if body:
            headers["Range"] = f"bytes={len(body)}-"
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=300) as response:
            if response.status != 206:  # the whole file, not the rest of it
                body = b""
            try:
                return body + response.read()
            except http.client.IncompleteRead as cut:
                body += cut.partial
    raise BuildError(f"{url} was cut short {RESUMES} times, at {len(body):,} bytes")


def http_download(url: str, dest: Path) -> None:
    """Stream ``url`` to ``dest``; the extract is too big to hold in memory.
    Raises BuildError if the server sends less than it announced."""
    with urllib.request.urlopen(url, timeout=300) as response, dest.open("wb") as out:
        size = response.headers["Content-Length"]
        shutil.copyfileobj(response, out, length=1 << 20)
        if size is not None and out.tell() != int(size):
            raise BuildError(f"{url} was cut short: {out.tell():,} of {size} bytes")


def resource_url(resource: Resource, get: HttpGet) -> str:
    """The resource's current download URL, resolved through CKAN at runtime."""
    query = urllib.parse.urlencode({"id": resource.resource_id})
    body = get(f"{CKAN_BASE}/api/3/action/resource_show?{query}")
    return json.loads(body)["result"]["url"]


def discovered_resources(source: Source, get: HttpGet) -> tuple[Resource, ...]:
    """CSV resources in the package's current resource list whose name matches
    ``source.resource_pattern``."""
    if source.resource_pattern is None:
        return ()
    query = urllib.parse.urlencode({"id": source.name})
    body = get(f"{CKAN_BASE}/api/3/action/package_show?{query}")
    return tuple(
        # Some CSVs' resource names lack the extension (the midblock counts').
        Resource(item["name"].removesuffix(".csv") + ".csv", item["id"])
        for item in json.loads(body)["result"]["resources"]
        if item["format"].upper() == "CSV"
        and re.fullmatch(source.resource_pattern, item["name"])
    )


def write_whole(dest: Path, payload: bytes) -> None:
    """Write via a ``.partial`` file, so an interrupted write never leaves a
    truncated ``dest`` that later runs would take as downloaded."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".partial")
    partial.write_bytes(payload)
    partial.replace(dest)


def fetch_resource(
    raw_dir: Path,
    source: Source,
    resource: Resource,
    today: date,
    force: bool,
    get: HttpGet,
) -> Path:
    existing = downloads(raw_dir, source, resource)
    if existing and not force:
        print(f"exists, skipping (use --force to refetch): {existing[-1].path}")
        return existing[-1].path
    dest = download_folder(raw_dir, source, today) / resource.filename
    url = resource_url(resource, get)
    print(f"fetching {url} ...")
    payload = get(url)
    write_whole(dest, payload)
    print(f"wrote {dest} ({len(payload):,} bytes)")
    return dest


def sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def archive_signal_timing(raw_dir: Path, today: date, get: HttpGet) -> str:
    """Save the timing feed as today's snapshot if its content changed, and log
    the check. An existing snapshot is never overwritten. Returns the result:
    ``saved``, ``unchanged`` or ``kept_existing``."""
    payload = get(resource_url(TIMING_ZIP, get))
    digest = sha256(payload)
    snapshots = downloads(raw_dir, SIGNAL_TIMING, TIMING_ZIP)
    dest = download_folder(raw_dir, SIGNAL_TIMING, today) / TIMING_ZIP.filename
    if snapshots and sha256(snapshots[-1].path.read_bytes()) == digest:
        result = "unchanged"
    elif dest.exists():
        result = "kept_existing"  # changed again today; never overwrite
    else:
        write_whole(dest, payload)
        result = "saved"
    log = raw_dir / SIGNAL_TIMING.name / SIGNAL_TIMING_CHECKS
    is_new = not log.exists()
    with log.open("a", encoding="utf-8", newline="\n") as handle:
        if is_new:
            handle.write("checked_on,sha256,result\n")
        handle.write(f"{today.isoformat()},{digest},{result}\n")
    print(f"signal timing {result} ({digest[:12]}), logged to {log}")
    return result


def fetch_extract(
    raw_dir: Path, today: date, force: bool, download: HttpDownload
) -> None:
    existing = downloads(raw_dir, GEOFABRIK, ONTARIO_PBF)
    if existing and not force:
        print(f"exists, skipping (use --force to refetch): {existing[-1].path}")
        return
    dest = download_folder(raw_dir, GEOFABRIK, today) / ONTARIO_PBF.filename
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".partial")
    print(f"fetching {GEOFABRIK_URL} ...")
    download(GEOFABRIK_URL, partial)
    partial.replace(dest)
    print(f"wrote {dest} ({dest.stat().st_size:,} bytes)")


def fetch_snapshots(raw_dir: Path, today: date, download: HttpDownload) -> None:
    for year in range(FIRST_SNAPSHOT_YEAR, today.year + 1):
        resource = snapshot(year)
        if downloads(raw_dir, SNAPSHOTS, resource):
            continue
        dest = download_folder(raw_dir, SNAPSHOTS, today) / resource.filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        partial = dest.with_name(dest.name + ".partial")
        url = GEOFABRIK_SNAPSHOT_URL + resource.filename
        print(f"fetching {url} ...")
        download(url, partial)
        partial.replace(dest)
        print(f"wrote {dest} ({dest.stat().st_size:,} bytes)")


def fetch_census(
    raw_dir: Path, today: date, force: bool, download: HttpDownload
) -> list[tuple[str, Path]]:
    """Download each census's two files, skipping those already downloaded
    unless ``force``. Statistics Canada may refuse automated downloads: a
    refused file is reported, not raised, and returned as ``(url, dest)``."""
    refused = []
    for census in CENSUSES:
        for resource, url in (
            (census.attributes, census.attributes_url),
            (census.boundaries, census.boundaries_url),
        ):
            existing = downloads(raw_dir, STATCAN_CENSUS, resource)
            if existing and not force:
                print(f"exists, skipping (use --force to refetch): {existing[-1].path}")
                continue
            dest = download_folder(raw_dir, STATCAN_CENSUS, today) / resource.filename
            partial = dest.with_name(dest.name + ".partial")
            print(f"fetching {url} ...")
            try:
                partial.parent.mkdir(parents=True, exist_ok=True)
                download(url, partial)
            except urllib.error.URLError as error:  # HTTPError included
                partial.unlink(missing_ok=True)
                if not any(partial.parent.iterdir()):
                    partial.parent.rmdir()
                print(f"refused: {url} ({error})")
                refused.append((url, dest))
                continue
            partial.replace(dest)
            print(f"wrote {dest} ({dest.stat().st_size:,} bytes)")
    if refused:
        print(
            "Statistics Canada refused automated downloads. Please download by "
            "hand: open each URL in a browser and save the file, unchanged, at "
            "the path shown (the folder name is the download date):"
        )
        for url, dest in refused:
            print(f"  {url}\n    -> {dest}")
    return refused


def climate_url(period: ClimatePeriod) -> str:
    """The bulk CSV of one station-month (``timeframe`` 1, hourly) or
    station-year (2, daily)."""
    query = {
        "format": "csv",
        "stationID": period.record.station_id,
        "Year": period.year,
        "Month": period.month or 1,
        "Day": 1,
        "timeframe": 1 if period.month else 2,
    }
    return f"{CLIMATE_URL}?{urllib.parse.urlencode(query)}"


def fetch_climate(raw_dir: Path, today: date, force: bool, get: HttpGet) -> None:
    for record in CLIMATE_RECORDS:
        for period in climate_periods(record, today):
            found = downloads(raw_dir, record.source, period.resource)
            if not force and any(f.download_date > period.last_day for f in found):
                continue
            url = climate_url(period)
            print(f"fetching {url} ...")
            dest = download_folder(raw_dir, record.source, today)
            payload = get(url)
            # The site can answer 200 with its HTML page instead of the CSV.
            if not payload.removeprefix(b"\xef\xbb\xbf").startswith(b'"Longitude (x)"'):
                raise BuildError(f"{url} returned {payload[:40]!r}, not a climate CSV")
            write_whole(dest / period.resource.filename, payload)
            time.sleep(PAUSE_SECONDS)


def fetch(
    raw_dir: Path,
    force: bool = False,
    today: date | None = None,
    get: HttpGet = http_get,
    download: HttpDownload = http_download,
) -> None:
    """Download every source's resources into the raw stage."""
    today = today or date.today()
    raw_dir = Path(raw_dir)
    for source in SOURCES:
        for resource in source.resources + discovered_resources(source, get):
            fetch_resource(raw_dir, source, resource, today, force, get)
    archive_signal_timing(raw_dir, today, get)
    fetch_extract(raw_dir, today, force, download)
    fetch_snapshots(raw_dir, today, download)
    fetch_archive(raw_dir, today, download)
    fetch_census(raw_dir, today, force, download)
    fetch_climate(raw_dir, today, force, get)
