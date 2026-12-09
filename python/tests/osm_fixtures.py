"""Fakes for ``fetch``'s OpenStreetMap downloads, and hand-made raw OSM files."""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import osmium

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


# An ohsome v2 extraction's rows: (osm_type, osm_id, version, edit_timestamp,
# valid_to_timestamp, tags). 2222-01-01 marks the current version.
OhsomeRow = tuple[str, int, int, str, str, dict[str, str]]


def write_ohsome(raw_dir: Path, name: str, rows: list[OhsomeRow], day: str) -> Path:
    """A saved ohsome response, with the GeoParquet columns its v2 API documents
    (geometry left out: staging doesn't read it)."""
    import duckdb

    folder = raw_dir / "ohsome" / day
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.parquet"
    values = ", ".join(
        f"('{kind}', {osm_id}, {version}, TIMESTAMP '{start}', TIMESTAMP '{end}', "
        f"MAP {{{', '.join(f'{k!r}: {v!r}' for k, v in tags.items())}}})"
        for kind, osm_id, version, start, end, tags in rows
    )
    duckdb.execute(f"""
        COPY (SELECT * FROM (VALUES {values}) AS t(osm_type, osm_id, version,
            edit_timestamp, valid_to_timestamp, tags))
        TO '{path}' (FORMAT parquet)
        """)
    (folder / f"{name}.query.json").write_text(json.dumps({"queried_on": day}))
    return path
