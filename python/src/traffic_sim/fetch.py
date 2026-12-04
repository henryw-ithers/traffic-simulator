"""The fetch command: download raw files from Toronto Open Data (ADR-0010).

Each resource is saved exactly as published at
``<raw_dir>/<source>/<today>/<filename>``. A resource already downloaded on
any date is skipped unless ``force`` is set, so re-running doesn't hit the
City's servers needlessly.
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import date
from pathlib import Path

from traffic_sim.raw import SOURCES, Resource, Source, download_folder, downloads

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
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".partial")
    partial.write_bytes(payload)
    partial.replace(dest)
    print(f"wrote {dest} ({len(payload):,} bytes)")
    return dest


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
