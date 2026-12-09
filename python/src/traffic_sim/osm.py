"""Stage OpenStreetMap from the Geofabrik extract (ADR-0016, issue #26).

``stage_osm`` reads the latest extract with pyosmium, keeps the ``highway``
ways with a node inside the Study Area's bounding box plus a buffer and the
turn-restriction relations that use them, and writes:

- ``staged/osm_ways.parquet``: one row per way, with its tags and geometry;
- ``staged/osm_turn_restrictions.parquet``: one row per restriction relation,
  with its from, via and to members and the Centreline intersection at its via;
- ``staged/osm_segment_ways.parquet``: each Centreline road segment's matching
  OSM road, where one is found.

``stage_osm_history`` stages the January 1 snapshots (ADR-0016 amendment 2),
with today's extract, as ``staged/osm_first_seen.parquet``.

Every table records the extract's download date in ``provenance`` and
Geofabrik's data timestamp (the extract header's replication timestamp, UTC)
in ``osm_timestamp``.
"""

from __future__ import annotations

import json
import tempfile
from datetime import date
from pathlib import Path

import duckdb
import osmium

from traffic_sim.marts import (
    NEAREST_INTERSECTION_TOLERANCE_M,
    ROAD_CLASS_CODES,
    projected,
)
from traffic_sim.raw import (
    FIRST_SNAPSHOT_YEAR,
    GEOFABRIK,
    ONTARIO_PBF,
    SNAPSHOTS,
    downloads,
    latest,
    snapshot,
)
from traffic_sim.staging import provenance_sql, sql_string

AOI_BUFFER_DEGREES = 0.01
"""About 1 km round the Study Area's bounding box, so roads at its edge keep
their far ends."""

VEHICLE_HIGHWAYS = (
    "motorway",
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "motorway_link",
    "trunk_link",
    "primary_link",
    "secondary_link",
    "tertiary_link",
    "unclassified",
    "residential",
    "living_street",
    "service",
)
"""OSM ``highway`` values that carry cars, the only ones matched to the Centreline."""

SEGMENT_MATCH_TOLERANCE_M = 20.0
"""How far an OSM road may sit from each of a Centreline segment's quarter,
half and three-quarter points to match it. A cross street passes near one of
the three at most, so it never matches."""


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


def read_extract(
    path: Path, aoi: list[float], ways_out: Path, restrictions_out: Path
) -> str:
    """Write the kept ways and restrictions as JSON lines; return the extract's
    data timestamp."""
    xmin, ymin, xmax, ymax = aoi
    kept: set[int] = set()
    nodes: dict[int, tuple[float, float]] = {}
    processor = (
        osmium.FileProcessor(str(path))
        .with_locations()
        .with_filter(osmium.filter.KeyFilter("highway", "type"))
    )
    timestamp = processor.header.get("osmosis_replication_timestamp")
    with (
        ways_out.open("w", encoding="utf-8") as ways,
        restrictions_out.open("w", encoding="utf-8") as restrictions,
    ):
        for obj in processor:
            if obj.is_way() and "highway" in obj.tags:
                points = [
                    (n.ref, n.lon, n.lat) for n in obj.nodes if n.location.valid()
                ]
                inside = any(
                    xmin <= lon <= xmax and ymin <= lat <= ymax
                    for _, lon, lat in points
                )
                if not inside or len(points) < 2:
                    continue
                kept.add(obj.id)
                nodes.update((ref, (lon, lat)) for ref, lon, lat in points)
                line = ", ".join(f"{lon} {lat}" for _, lon, lat in points)
                record = {
                    "osm_way_id": obj.id,
                    "tags": dict(obj.tags),
                    "wkt": f"LINESTRING ({line})",
                }
                ways.write(json.dumps(record) + "\n")
            elif obj.is_relation() and obj.tags.get("type") == "restriction":
                members = [(m.type, m.ref, m.role) for m in obj.members]
                if not any(kind == "w" and ref in kept for kind, ref, _ in members):
                    continue
                via_node = next(
                    (
                        ref
                        for kind, ref, role in members
                        if role == "via" and kind == "n"
                    ),
                    None,
                )
                record = {
                    "osm_relation_id": obj.id,
                    "tags": dict(obj.tags),
                    "from_way_id": next(
                        (r for k, r, role in members if role == "from" and k == "w"),
                        None,
                    ),
                    "via_node_id": via_node,
                    "via_way_ids": [
                        r for k, r, role in members if role == "via" and k == "w"
                    ],
                    "to_way_id": next(
                        (r for k, r, role in members if role == "to" and k == "w"),
                        None,
                    ),
                    "via_lon_lat": nodes.get(via_node),
                }
                restrictions.write(json.dumps(record) + "\n")
    return timestamp


def stage_osm(
    con: duckdb.DuckDBPyConnection, raw_dir: Path, staged_dir: Path, study_area: Path
) -> None:
    raw = latest(raw_dir, GEOFABRIK, ONTARIO_PBF)
    provenance = provenance_sql(raw)
    with tempfile.TemporaryDirectory() as tmp:
        ways_json, restrictions_json = Path(tmp) / "ways.json", Path(tmp) / "r.json"
        timestamp = read_extract(
            raw.path, study_area_aoi(study_area), ways_json, restrictions_json
        )
        # UTC, as a plain timestamp like the other staged tables.
        osm_timestamp = (
            f"timezone('UTC', CAST({sql_string(timestamp)} AS TIMESTAMPTZ))"
            if timestamp
            else "CAST(NULL AS TIMESTAMP)"
        )
        # A table rather than a re-read of the Parquet, so the geometry keeps its
        # type when no way is kept.
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE osm_ways AS
                SELECT osm_way_id, tags['highway'] AS highway, tags['name'] AS name,
                    tags,
                    ST_SetCRS(ST_GeomFromText(wkt), 'OGC:CRS84') AS geometry,
                    {osm_timestamp} AS osm_timestamp,
                    {provenance} AS provenance
                FROM read_json({sql_string(ways_json)}, format = 'newline_delimited',
                    columns = {{'osm_way_id': 'BIGINT',
                        'tags': 'MAP(VARCHAR, VARCHAR)', 'wkt': 'VARCHAR'}})
                ORDER BY osm_way_id
            """)
        con.execute(
            f"COPY osm_ways TO {sql_string(staged_dir / 'osm_ways.parquet')} "
            "(FORMAT parquet)"
        )
        con.execute(f"""
            COPY (
                WITH r AS (
                    SELECT *, ST_Point(via_lon_lat[1], via_lon_lat[2]) AS via
                    FROM read_json({sql_string(restrictions_json)},
                        format = 'newline_delimited',
                        columns = {{'osm_relation_id': 'BIGINT',
                            'tags': 'MAP(VARCHAR, VARCHAR)', 'from_way_id': 'BIGINT',
                            'via_node_id': 'BIGINT', 'via_way_ids': 'BIGINT[]',
                            'to_way_id': 'BIGINT', 'via_lon_lat': 'DOUBLE[]'}})
                ),
                nearest AS (
                    SELECT r.osm_relation_id,
                        arg_min(i.centreline_intersection_id,
                            ST_Distance({projected("r.via")},
                                {projected("i.location")})) AS id
                    FROM r
                    JOIN read_parquet({sql_string(
                        staged_dir / "centreline_intersections.parquet")}) AS i
                        ON ST_DWithin({projected("r.via")}, {projected("i.location")},
                            {NEAREST_INTERSECTION_TOLERANCE_M})
                    GROUP BY r.osm_relation_id
                )
                SELECT r.osm_relation_id, r.tags['restriction'] AS restriction,
                    r.tags, r.from_way_id, r.via_node_id, r.via_way_ids, r.to_way_id,
                    ST_SetCRS(r.via, 'OGC:CRS84') AS via_location,
                    nearest.id AS centreline_intersection_id,
                    {osm_timestamp} AS osm_timestamp,
                    list_distinct(list_concat({provenance}, i.provenance))
                        AS provenance
                FROM r
                LEFT JOIN nearest USING (osm_relation_id)
                LEFT JOIN read_parquet({sql_string(
                    staged_dir / "centreline_intersections.parquet")}) AS i
                    ON i.centreline_intersection_id = nearest.id
                ORDER BY osm_relation_id
            ) TO {sql_string(staged_dir / "osm_turn_restrictions.parquet")}
                (FORMAT parquet)
            """)
    match_segments(con, staged_dir)


def match_segments(con: duckdb.DuckDBPyConnection, staged_dir: Path) -> None:
    """Match each Centreline road segment to the OSM car road nearest its
    quarter, half and three-quarter points, all within the tolerance."""
    highways = ", ".join(sql_string(value) for value in VEHICLE_HIGHWAYS)
    tolerance = SEGMENT_MATCH_TOLERANCE_M
    con.execute(f"""
        COPY (
            WITH w AS (
                SELECT osm_way_id, provenance, {projected("geometry")} AS xy
                FROM osm_ways
                WHERE highway IN ({highways})
            ),
            s AS (
                SELECT centreline_segment_id, provenance, line,
                    ST_LineInterpolatePoint(line, 0.25) AS p1,
                    ST_LineInterpolatePoint(line, 0.5) AS p2,
                    ST_LineInterpolatePoint(line, 0.75) AS p3
                FROM (
                    SELECT centreline_segment_id, provenance,
                        {projected("ST_Dump(ST_LineMerge(geometry))[1].geom")} AS line
                    FROM read_parquet({sql_string(
                        staged_dir / "centreline_segments.parquet")})
                    WHERE {ROAD_CLASS_CODES}
                )
            ),
            candidates AS (
                SELECT s.centreline_segment_id, w.osm_way_id,
                    ST_Distance(w.xy, s.p1) AS d1, ST_Distance(w.xy, s.p2) AS d2,
                    ST_Distance(w.xy, s.p3) AS d3,
                    list_distinct(list_concat(s.provenance, w.provenance))
                        AS provenance
                FROM s JOIN w ON ST_DWithin(w.xy, s.p2, {tolerance})
            )
            SELECT centreline_segment_id, osm_way_id, d2 AS match_distance_m,
                provenance
            FROM candidates
            WHERE greatest(d1, d2, d3) <= {tolerance}
            QUALIFY row_number() OVER (
                PARTITION BY centreline_segment_id
                ORDER BY d1 + d2 + d3, osm_way_id) = 1
            ORDER BY centreline_segment_id
        ) TO {sql_string(staged_dir / "osm_segment_ways.parquet")} (FORMAT parquet)
        """)


TRACKED_TAGS = {
    "turn_restrictions": (
        "restriction",
        "e.key LIKE 'restriction%' OR e.key IN ('except', 'day_on', 'day_off', "
        "'hour_on', 'hour_off')",
    ),
    "oneway": ("oneway", "e.key LIKE 'oneway%'"),
}
"""Per history: the tag whose value is reported, and the tags (as a condition
on a map entry ``e``) whose change counts as a change."""


def stage_osm_history(
    con: duckdb.DuckDBPyConnection, raw_dir: Path, staged_dir: Path, study_area: Path
) -> Path | None:
    """``staged/osm_first_seen.parquet``: for each turn-restriction relation and
    each way tagged ``oneway`` in any January 1 snapshot or in today's extract
    (all clipped alike), the first and last date it is seen with those tags,
    ``tags_since`` (the first date of its latest unbroken run of snapshots with
    unchanged tracked tags) and its latest ``value``. Dates are each snapshot's
    January 1, and today's extract's data date.

    Skipped, returning None, when no snapshot is downloaded.
    """
    found = [
        raw
        for year in range(FIRST_SNAPSHOT_YEAR, date.today().year + 1)
        for raw in downloads(raw_dir, SNAPSHOTS, snapshot(year))[-1:]
    ]
    if not found:
        print("no OpenStreetMap snapshots downloaded: skipping staged/osm_first_seen")
        return None
    aoi = study_area_aoi(study_area)
    out = staged_dir / "osm_first_seen.parquet"
    observed = []
    with tempfile.TemporaryDirectory() as tmp:
        for raw in found:
            ways_json = Path(tmp) / f"{raw.path.stem}.ways.json"
            restrictions_json = Path(tmp) / f"{raw.path.stem}.r.json"
            print(f"reading {raw.path} ...")
            read_extract(raw.path, aoi, ways_json, restrictions_json)
            year = 2000 + int(raw.path.name.removeprefix("ontario-")[:2])
            for history, path, key in [
                ("oneway", ways_json, "osm_way_id"),
                ("turn_restrictions", restrictions_json, "osm_relation_id"),
            ]:
                observed.append(f"""
                    SELECT '{history}' AS history, {key} AS osm_id,
                        DATE '{year}-01-01' AS seen, tags
                    FROM read_json({sql_string(path)}, format = 'newline_delimited',
                        columns = {{'{key}': 'BIGINT',
                            'tags': 'MAP(VARCHAR, VARCHAR)'}})
                    """)
        for history, table, key in [
            ("oneway", "osm_ways", "osm_way_id"),
            ("turn_restrictions", "osm_turn_restrictions", "osm_relation_id"),
        ]:
            observed.append(f"""
                SELECT '{history}' AS history, {key} AS osm_id,
                    CAST(osm_timestamp AS DATE) AS seen, tags
                FROM read_parquet({sql_string(staged_dir / f"{table}.parquet")})
                """)
        tracked = " ".join(
            f"WHEN {sql_string(name)} "
            f"THEN list_filter(map_entries(tags), lambda e: {cond})"
            for name, (_, cond) in TRACKED_TAGS.items()
        )
        value = " ".join(
            f"WHEN {sql_string(name)} THEN tags[{sql_string(key)}]"
            for name, (key, _) in TRACKED_TAGS.items()
        )
        extract = latest(raw_dir, GEOFABRIK, ONTARIO_PBF)
        dates = {raw.download_date: raw for raw in found}  # one entry per download
        con.execute(f"""
            COPY (
                WITH observed AS ({" UNION ALL ".join(observed)}),
                versions AS (
                    SELECT history, osm_id, seen,
                        CASE history {value} END AS value,
                        CAST(map_from_entries(list_sort(CASE history {tracked} END))
                            AS VARCHAR) AS tracked,
                        dense_rank() OVER (ORDER BY seen) AS snapshot_number
                    FROM observed
                ),
                marked AS (
                    SELECT *,
                        tracked IS DISTINCT FROM lag(tracked) OVER w
                        OR snapshot_number - lag(snapshot_number) OVER w > 1
                            AS changed
                    FROM versions
                    WHERE tracked <> '{{}}'
                    WINDOW w AS (PARTITION BY history, osm_id ORDER BY seen)
                )
                SELECT history,
                    CASE history WHEN 'oneway' THEN 'way' ELSE 'relation' END
                        AS osm_type,
                    osm_id, min(seen) AS first_seen, max(seen) AS last_seen,
                    max(seen) FILTER (changed) AS tags_since,
                    arg_max(value, seen) AS value,
                    {provenance_sql(extract, *dates.values())} AS provenance
                FROM marked
                GROUP BY ALL
                ORDER BY history, osm_id
            ) TO {sql_string(out)} (FORMAT parquet)
            """)
    return out
