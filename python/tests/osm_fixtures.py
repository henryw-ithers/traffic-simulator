"""Fakes for ``fetch``'s OpenStreetMap downloads, and hand-made raw OSM files."""

import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import osmium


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


EXTRACT_DATE = "2026-12-08"
EXTRACT_TIMESTAMP = "2026-12-07T21:21:02Z"

# A node is (id, lon, lat); a way (id, node ids, tags); a relation
# (id, [(member type, ref, role)], tags).
Node = tuple[int, float, float]
Way = tuple[int, list[int], dict[str, str]]
Relation = tuple[int, list[tuple[str, int, str]], dict[str, str]]


def write_extract(
    raw_dir: Path,
    nodes: list[Node] = (),
    ways: list[Way] = (),
    relations: list[Relation] = (),
    day: str = EXTRACT_DATE,
) -> Path:
    """A hand-made Geofabrik extract, as an ``.osm.pbf`` with its header timestamp."""
    folder = raw_dir / "geofabrik-ontario" / day
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "ontario-latest.osm.pbf"
    header = osmium.io.Header()
    header.set("osmosis_replication_timestamp", EXTRACT_TIMESTAMP)
    writer = osmium.SimpleWriter(str(path), header=header, overwrite=True)
    try:
        for node_id, lon, lat in nodes:
            writer.add_node(osmium.osm.mutable.Node(id=node_id, location=(lon, lat)))
        for way_id, refs, tags in ways:
            writer.add_way(osmium.osm.mutable.Way(id=way_id, nodes=refs, tags=tags))
        for relation_id, members, tags in relations:
            writer.add_relation(
                osmium.osm.mutable.Relation(id=relation_id, members=members, tags=tags)
            )
    finally:
        writer.close()
    return path


# A version in the full history: (id, version, timestamp, visible, tags).
Version = tuple[int, int, str, bool, dict[str, str]]


def write_history(
    raw_dir: Path,
    ways: list[Version] = (),
    relations: list[Version] = (),
    day: str = EXTRACT_DATE,
) -> Path:
    """A hand-made Geofabrik full-history extract (``.osh.pbf``). Every version
    carries a user name and ID, as internal extracts do, so tests can check
    they're never staged."""
    folder = raw_dir / "geofabrik-ontario-history" / day
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "ontario-internal.osh.pbf"
    writer = osmium.SimpleWriter(str(path), overwrite=True)

    def common(osm_id: int, version: int, stamp: str, visible: bool) -> dict:
        when = datetime.fromisoformat(stamp).replace(tzinfo=UTC)
        return {
            "id": osm_id,
            "version": version,
            "timestamp": when,
            "visible": visible,
            "user": "mapper",
            "uid": 4242,
            "changeset": 1,
        }

    try:
        for osm_id, version, stamp, visible, tags in ways:
            stamped = common(osm_id, version, stamp, visible)
            writer.add_way(osmium.osm.mutable.Way(**stamped, nodes=[1, 2], tags=tags))
        for osm_id, version, stamp, visible, tags in relations:
            stamped = common(osm_id, version, stamp, visible)
            writer.add_relation(
                osmium.osm.mutable.Relation(**stamped, members=[], tags=tags)
            )
    finally:
        writer.close()
    return path
