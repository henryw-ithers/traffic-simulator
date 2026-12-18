"""Businesses from the OpenStreetMap January 1 snapshots (issue #43).

``stage_osm_businesses`` reads every January 1 snapshot (ADR-0016 amendment
2) and writes ``staged/osm_businesses.parquet``: one row per business in each
snapshot, with the snapshot's date, the business's ``shop``, ``office`` and
``amenity`` tags and its location. The examples count them within 500 m of
each intersection (``traffic_sim.examples.businesses``).

A business is an OSM node or way with a ``shop``, ``office`` or ``amenity``
tag that ``is_business`` accepts: any ``shop`` or ``office`` value but the
ones in ``NOT_BUSINESS_VALUES``, and any ``amenity`` value but the street
furniture, parking and similar unattended fixtures in
``NOT_BUSINESS_AMENITIES``. A way's location is the centre of its outline (a
closed way is taken as an area). Relations (multipolygons) aren't read: they
need every member's geometry, and few businesses are mapped that way. Only
businesses within the bounding box of every Centreline intersection, plus
``BUFFER_DEGREES``, are kept, so an intersection at the city's edge still sees
all of its 500 m.
"""

from __future__ import annotations

import json
import tempfile
from datetime import date
from pathlib import Path

import duckdb
import osmium

from traffic_sim.raw import FIRST_SNAPSHOT_YEAR, SNAPSHOTS, downloads, snapshot
from traffic_sim.staging import provenance_sql, sql_string

BUSINESS_KEYS = ("shop", "office", "amenity")
"""The OSM keys that can make a feature a business."""

NOT_BUSINESS_VALUES = frozenset({"no", "none", "vacant", "disused", "closed"})
"""``shop`` or ``office`` values that say there's no business there."""

NOT_BUSINESS_AMENITIES = frozenset(
    {
        # parking
        "parking",
        "parking_space",
        "parking_entrance",
        "bicycle_parking",
        "motorcycle_parking",
        # street furniture and small unattended fixtures
        "bench",
        "waste_basket",
        "waste_disposal",
        "recycling",
        "drinking_water",
        "water_point",
        "fountain",
        "toilets",
        "shelter",
        "post_box",
        "letter_box",
        "parcel_locker",
        "telephone",
        "vending_machine",
        "atm",
        "bicycle_repair_station",
        "bicycle_rental",
        "kick-scooter_rental",
        "charging_station",
        "compressed_air",
        "clock",
        "bbq",
        "grit_bin",
        "give_box",
        "public_bookcase",
        "dog_toilet",
        "hunting_stand",
        "loading_dock",
        "lounger",
        "picnic_table",
        "table",
        "smoking_area",
        "vacuum_cleaner",
        "watering_place",
        "taxi",
        "car_sharing",
        "trolley_bay",
        "relay_box",
        "clothing_donation",
        "ticket_validator",
        "green_roof",
        "gas_pump",
        "binoculars",
        "sign",
        "parking_exit",
        "parking_booth",
        "message_board",
        "shower",
        "cart_return",
        "stage",
        "dressing_room",
        "library_dropoff",
        "dumpster",
        "payment_terminal",
        "sunscreen",
        "weighbridge",
        "lamp_post",
        "departure_board",
        "mile_post",
        "photo_booth",
        "luggage_locker",
        "locker",
        "baking_oven",
        "signal",
        "emergency_exit",
        "telephone_pole",
        "splash_pad",
        "garage_door",
        "passenger_pick_up_drop_off",
        "passenger_pick_up_and_drop_off",
        "boat_storage",
        "pit",
        "dish",
        "murmur_listening_post",
        "one_zone_wifi",
        "fixme",
        # not a business
        "no",
        "none",
        "vacant",
        "disused",
        "closed",
    }
)
"""``amenity`` values that aren't businesses: parking, street furniture and
similar unattended fixtures. Set from every ``amenity`` value seen at least
twice in Toronto in the 1 January 2026 snapshot (issue #43)."""

BUFFER_DEGREES = 0.01
"""About 800 m (longitude) to 1.1 km (latitude) round the intersections'
bounding box: more than the 500 m the examples count within."""


def is_business(tags: dict[str, str]) -> bool:
    """Whether a feature with these OSM tags is a business: one of its
    ``shop``, ``office`` or ``amenity`` values (a tag may hold several,
    separated by ``;``) isn't excluded."""
    excluded = {
        "shop": NOT_BUSINESS_VALUES,
        "office": NOT_BUSINESS_VALUES,
        "amenity": NOT_BUSINESS_AMENITIES,
    }
    return any(
        value.strip() not in excluded[key]
        for key in BUSINESS_KEYS
        if key in tags
        for value in tags[key].split(";")
    )


def read_businesses(path: Path, box: list[float], out: Path) -> None:
    """Write the businesses in snapshot ``path`` inside ``box`` (``[xmin, ymin,
    xmax, ymax]``) as JSON lines."""
    xmin, ymin, xmax, ymax = box
    processor = (
        osmium.FileProcessor(str(path))
        .with_locations()
        .with_filter(osmium.filter.KeyFilter(*BUSINESS_KEYS))
    )
    with out.open("w", encoding="utf-8") as lines:
        for obj in processor:
            if obj.is_relation() or not is_business(obj.tags):
                continue
            if obj.is_node():
                points = [(obj.location.lon, obj.location.lat)]
            else:
                points = [(n.lon, n.lat) for n in obj.nodes if n.location.valid()]
            if not points:
                continue
            lon = sum(p[0] for p in points) / len(points)
            lat = sum(p[1] for p in points) / len(points)
            if not (xmin <= lon <= xmax and ymin <= lat <= ymax):
                continue
            coords = ", ".join(f"{x} {y}" for x, y in points)
            if len(points) == 1:
                wkt = f"POINT ({coords})"
            elif len(points) >= 4 and points[0] == points[-1]:
                wkt = f"POLYGON (({coords}))"
            else:
                wkt = f"LINESTRING ({coords})"
            record = {
                "osm_type": "node" if obj.is_node() else "way",
                "osm_id": obj.id,
                **{key: obj.tags.get(key) for key in BUSINESS_KEYS},
                "wkt": wkt,
            }
            lines.write(json.dumps(record) + "\n")


def stage_osm_businesses(
    con: duckdb.DuckDBPyConnection, raw_dir: Path, staged_dir: Path, marts_dir: Path
) -> Path | None:
    """``staged/osm_businesses.parquet``: ``snapshot_date`` (the snapshot's
    January 1), ``osm_type``, ``osm_id``, ``shop``, ``office``, ``amenity``,
    ``location`` (a point) and ``provenance``, one row per business in each
    snapshot. The box is ``marts/centreline_intersections.parquet``'s.

    Skipped, returning None, when no snapshot is downloaded.
    """
    found = [
        raw
        for year in range(FIRST_SNAPSHOT_YEAR, date.today().year + 1)
        for raw in downloads(raw_dir, SNAPSHOTS, snapshot(year))[-1:]
    ]
    if not found:
        print("no OpenStreetMap snapshots downloaded: skipping staged/osm_businesses")
        return None
    intersections = sql_string(marts_dir / "centreline_intersections.parquet")
    [box] = con.execute(f"""
        SELECT min(ST_X(location)), min(ST_Y(location)),
            max(ST_X(location)), max(ST_Y(location))
        FROM read_parquet({intersections})
        """).fetchall()
    pad = BUFFER_DEGREES
    box = [box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad]
    out = staged_dir / "osm_businesses.parquet"
    selects = []
    with tempfile.TemporaryDirectory() as tmp:
        for raw in found:
            path = Path(tmp) / f"{raw.path.stem}.json"
            print(f"reading businesses from {raw.path} ...")
            read_businesses(raw.path, box, path)
            year = 2000 + int(raw.path.name.removeprefix("ontario-")[:2])
            selects.append(f"""
                SELECT DATE '{year}-01-01' AS snapshot_date, osm_type, osm_id,
                    shop, office, amenity,
                    ST_SetCRS(ST_Centroid(ST_GeomFromText(wkt)), 'OGC:CRS84')
                        AS location,
                    list_distinct(list_concat({provenance_sql(raw)},
                        (SELECT any_value(provenance)
                            FROM read_parquet({intersections})))) AS provenance
                FROM read_json({sql_string(path)}, format = 'newline_delimited',
                    columns = {{'osm_type': 'VARCHAR', 'osm_id': 'BIGINT',
                        'shop': 'VARCHAR', 'office': 'VARCHAR',
                        'amenity': 'VARCHAR', 'wkt': 'VARCHAR'}})
                """)
        con.execute(f"""
            COPY (
                {" UNION ALL ".join(selects)}
                ORDER BY snapshot_date, osm_type, osm_id
            ) TO {sql_string(out)} (FORMAT parquet)
            """)
    return out
