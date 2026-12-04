"""The fetch command: download raw files from Toronto Open Data (ADR-0010).

Each resource is saved exactly as published at
``<raw_dir>/<source>/<today>/<filename>``. A resource already downloaded on
any date is skipped unless ``force`` is set, so re-running doesn't hit the
City's servers needlessly.

Traffic Signal Timing is the exception: it is downloaded on every run, and a
new dated snapshot is saved only when its content hash differs from the latest
one on disk. Every check is appended to ``<raw_dir>/<source>/checks.csv``.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import date
from pathlib import Path

from traffic_sim.raw import (
    SIGNAL_TIMING,
    SIGNAL_TIMING_CHECKS,
    SOURCES,
    TIMING_ZIP,
    Resource,
    Source,
    download_folder,
    downloads,
)

CKAN_BASE = "https://ckan0.cf.opendata.inter.prod-toronto.ca"

HttpGet = Callable[[str], bytes]


def http_get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=300) as response:
        return response.read()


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
        Resource(item["name"], item["id"])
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


def fetch(
    raw_dir: Path,
    force: bool = False,
    today: date | None = None,
    get: HttpGet = http_get,
) -> None:
    """Download every source's resources into the raw stage."""
    today = today or date.today()
    for source in SOURCES:
        for resource in source.resources + discovered_resources(source, get):
            fetch_resource(Path(raw_dir), source, resource, today, force, get)
    archive_signal_timing(Path(raw_dir), today, get)
