"""The fetch command: download raw files from Toronto Open Data (ADR-0010).

Each resource is saved exactly as published at
``<raw_dir>/<source>/<today>/<filename>``. A resource already downloaded on
any date is skipped unless ``force`` is set, so re-running doesn't hit the
City's servers needlessly.

Traffic Signal Timing is the exception: it is downloaded on every run, and a
new dated snapshot is saved only when its content hash differs from the latest
one on disk. Every check is appended to ``<raw_dir>/<source>/checks.csv``.

OpenStreetMap (ADR-0016) follows the skip-unless-forced rule: Geofabrik's
Ontario extract, and each ohsome history query's response saved beside the
query that produced it. ohsome needs an API key in ``OHSOME_API_KEY``; without
one its queries are skipped with a message.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import date
from pathlib import Path

from traffic_sim.pipeline import STUDY_AREA_FILE
from traffic_sim.raw import (
    GEOFABRIK,
    GEOFABRIK_URL,
    OHSOME,
    OHSOME_QUERIES,
    ONTARIO_PBF,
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

OHSOME_BASE = "https://api.heigit.org/ohsome-api/v2"
AOI_BUFFER_DEGREES = 0.01
"""About 1 km round the Study Area's bounding box, so roads at its edge keep
their far ends."""

HttpGet = Callable[[str], bytes]
HttpDownload = Callable[[str, Path], None]
Ohsome = Callable[[str, dict | None], bytes]
"""An ohsome API call: a path under the API root and a JSON body to POST, or
``None`` to GET."""


class MissingApiKey(RuntimeError):
    """``OHSOME_API_KEY`` isn't set."""


def http_get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=300) as response:
        return response.read()


def http_download(url: str, dest: Path) -> None:
    """Stream ``url`` to ``dest``; the extract is too big to hold in memory."""
    with urllib.request.urlopen(url, timeout=300) as response, dest.open("wb") as out:
        shutil.copyfileobj(response, out, length=1 << 20)


def ohsome_request(path: str, body: dict | None) -> bytes:
    key = os.environ.get("OHSOME_API_KEY")
    if not key:
        raise MissingApiKey("OHSOME_API_KEY is not set")
    request = urllib.request.Request(
        f"{OHSOME_BASE}/{path}",
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": key, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=600) as response:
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


def study_area_aoi(study_area: Path) -> list[float]:
    """``[xmin, ymin, xmax, ymax]``: the Study Area's bounding box plus the buffer."""
    features = json.loads(Path(study_area).read_text())["features"]
    points = [
        point
        for feature in features
        for ring in feature["geometry"]["coordinates"]
        for point in ring
    ]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    pad = AOI_BUFFER_DEGREES
    return [min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad]


def fetch_ohsome(
    raw_dir: Path, today: date, force: bool, ohsome: Ohsome, aoi: list[float]
) -> None:
    pending = [
        query
        for query in OHSOME_QUERIES
        if force or not downloads(raw_dir, OHSOME, query.resource)
    ]
    if not pending:
        print("ohsome history exists, skipping (use --force to refetch)")
        return
    try:
        extent = json.loads(ohsome("metadata", None))["temporalExtent"]
    except MissingApiKey as error:
        print(f"skipping ohsome history: {error} (see docs/data-sources.md)")
        return
    folder = download_folder(raw_dir, OHSOME, today)
    for query in pending:
        body = {
            "aoi": aoi,
            "filter": query.filter,
            "time": {"start": extent["start"], "end": extent["end"]},
        }
        print(f"querying ohsome {query.endpoint}: {query.filter} ...")
        payload = ohsome(query.endpoint, body)
        write_whole(folder / query.resource.filename, payload)
        record = {
            "url": f"{OHSOME_BASE}/{query.endpoint}",
            "body": body,
            "queried_on": today.isoformat(),
        }
        write_whole(
            folder / f"{query.name}.query.json",
            (json.dumps(record, indent=2) + "\n").encode(),
        )
        print(f"wrote {folder / query.resource.filename} ({len(payload):,} bytes)")


def fetch(
    raw_dir: Path,
    force: bool = False,
    today: date | None = None,
    get: HttpGet = http_get,
    download: HttpDownload = http_download,
    ohsome: Ohsome = ohsome_request,
    study_area: Path = STUDY_AREA_FILE,
) -> None:
    """Download every source's resources into the raw stage."""
    today = today or date.today()
    raw_dir = Path(raw_dir)
    for source in SOURCES:
        for resource in source.resources + discovered_resources(source, get):
            fetch_resource(raw_dir, source, resource, today, force, get)
    archive_signal_timing(raw_dir, today, get)
    fetch_extract(raw_dir, today, force, download)
    fetch_ohsome(raw_dir, today, force, ohsome, study_area_aoi(study_area))
