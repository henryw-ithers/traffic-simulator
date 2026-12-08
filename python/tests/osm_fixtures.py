"""Fakes for ``fetch``'s OpenStreetMap downloads, and hand-made raw OSM files."""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

OHSOME_METADATA = {
    "apiVersion": "2.1.3",
    "temporalExtent": {"start": "2007-10-08T00:00:00Z", "end": "2026-12-07T21:00:00Z"},
}


def fake_get(url: str) -> bytes:
    """Toronto Open Data's CKAN API, with no package publishing extra files."""
    parsed = urlparse(url)
    query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
    if parsed.path.endswith("/package_show"):
        return json.dumps({"result": {"resources": []}}).encode()
    if parsed.path.endswith("/resource_show"):
        rid = query["id"]
        return json.dumps({"result": {"url": f"https://files/{rid}"}}).encode()
    return f"contents of {parsed.path}".encode()


def fake_download(url: str, dest: Path) -> None:
    dest.write_bytes(url.encode())


class FakeOhsome:
    """The ohsome API: metadata, and a named response per extraction filter."""

    def __init__(self) -> None:
        self.posts: list[tuple[str, dict]] = []

    def __call__(self, path: str, body: dict | None) -> bytes:
        if body is None:
            assert path == "metadata"
            return json.dumps(OHSOME_METADATA).encode()
        self.posts.append((path, body))
        name = "turn_restrictions" if "restriction" in body["filter"] else "oneway"
        return f"rows for {name}".encode()
