"""Fakes for ``fetch``'s OpenStreetMap downloads, and hand-made raw OSM files."""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import osmium

from weather_fixtures import CLIMATE_CSV


def fake_get(url: str) -> bytes:
    """Toronto Open Data's CKAN API, with no package publishing extra files."""
    parsed = urlparse(url)
    query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
    if parsed.path.endswith("/package_show"):
        return json.dumps({"result": {"resources": []}}).encode()
    if parsed.path.endswith("/resource_show"):
        rid = query["id"]
        return json.dumps({"result": {"url": f"https://files/{rid}"}}).encode()
    if parsed.netloc == "climate.weather.gc.ca":
        return CLIMATE_CSV
    return f"contents of {parsed.path}".encode()


def fake_download(url: str, dest: Path) -> None:
    dest.write_bytes(url.encode())


EXTRACT_DATE = "2026-12-08"
EXTRACT_TIMESTAMP = "2026-12-07T21:21:02Z"

# A node is (id, lon, lat) or (id, lon, lat, tags); a way (id, node ids, tags);
# a relation (id, [(member type, ref, role)], tags).
Node = tuple[int, float, float] | tuple[int, float, float, dict[str, str]]
Way = tuple[int, list[int], dict[str, str]]
Relation = tuple[int, list[tuple[str, int, str]], dict[str, str]]


def write_extract(
    raw_dir: Path,
    nodes: list[Node] = (),
    ways: list[Way] = (),
    relations: list[Relation] = (),
    day: str = EXTRACT_DATE,
    path: Path | None = None,
) -> Path:
    """A hand-made Geofabrik extract, as an ``.osm.pbf`` with its header timestamp."""
    path = path or raw_dir / "geofabrik-ontario" / day / "ontario-latest.osm.pbf"
    path.parent.mkdir(parents=True, exist_ok=True)
    header = osmium.io.Header()
    header.set("osmosis_replication_timestamp", EXTRACT_TIMESTAMP)
    writer = osmium.SimpleWriter(str(path), header=header, overwrite=True)
    try:
        for node_id, lon, lat, *tags in nodes:
            writer.add_node(
                osmium.osm.mutable.Node(
                    id=node_id, location=(lon, lat), tags=tags[0] if tags else {}
                )
            )
        for way_id, refs, tags in ways:
            writer.add_way(osmium.osm.mutable.Way(id=way_id, nodes=refs, tags=tags))
        for relation_id, members, tags in relations:
            writer.add_relation(
                osmium.osm.mutable.Relation(id=relation_id, members=members, tags=tags)
            )
    finally:
        writer.close()
    return path


def write_snapshot(
    raw_dir: Path,
    year: int,
    nodes: list[Node] = (),
    ways: list[Way] = (),
    relations: list[Relation] = (),
    day: str = EXTRACT_DATE,
) -> Path:
    """A hand-made January 1 snapshot, ``ontario-YY0101.osm.pbf``."""
    name = f"ontario-{year % 100:02}0101.osm.pbf"
    path = raw_dir / "geofabrik-ontario-snapshots" / day / name
    return write_extract(raw_dir, nodes, ways, relations, path=path)
