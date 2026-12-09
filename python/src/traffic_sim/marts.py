"""The marts stage (ADR-0010): joined, model-ready Parquet tables."""

from __future__ import annotations

import json
import tempfile
import zipfile
from pathlib import Path

import duckdb

from traffic_sim.layout_history import LayoutEvent
from traffic_sim.raw import TTC_GTFS, TTC_GTFS_ZIP, BuildError, latest
from traffic_sim.staging import provenance_sql, sql_string


def study_area_sql(study_area: Path) -> str:
    """A scalar SQL subquery for the Study Area polygon, from its GeoJSON file."""
    if not study_area.is_file():
        raise BuildError(f"missing Study Area file: {study_area}")
    # GeoJSON coordinates are always WGS84 lon/lat (RFC 7946), i.e. OGC:CRS84.
    features = json.loads(study_area.read_text())["features"]
    polygons = ", ".join(
        f"ST_GeomFromGeoJSON({sql_string(json.dumps(feature['geometry']))})"
        for feature in features
    )
    return (
        "(SELECT ST_SetCRS(ST_Union_Agg(g), 'OGC:CRS84') "
        f"FROM (SELECT unnest([{polygons}]) AS g))"
    )


FULL_TRAFFIC_SIGNAL = "coalesce(control_mode, '') NOT LIKE 'PA%'"
"""SQL condition on a signal's ``control_mode``: a full traffic signal, not a
pedestrian-actuated (PA) crossing. docs/queries/screening.sql repeats it."""

NEAREST_INTERSECTION_TOLERANCE_M = 30.0
"""How far a count location or signal without a usable Centreline ID may sit
from the Centreline intersection it is matched to."""

ROAD_CLASS_CODES = "road_class_code BETWEEN 201100 AND 201899"
"""Centreline feature codes that are roads (201xxx); railways, rivers, trails and
the like don't make an intersection leg."""

PROJECTED_CRS = "EPSG:2952"  # NAD83(CSRS) / MTM zone 10, metres, covers Toronto


def projected(column: str) -> str:
    return f"ST_Transform({column}, 'OGC:CRS84', {sql_string(PROJECTED_CRS)})"


def intersection_match_sql(locations: str, intersections: str) -> str:
    """A query matching each location to a Centreline intersection.

    ``locations`` has ``location_row``, ``xy`` (projected point),
    ``centreline_id`` and ``midblock``. Locations match by Centreline ID first.
    Those whose ID is missing or not in the Intersection File fall back to the
    nearest intersection, but only when exactly one lies within
    ``NEAREST_INTERSECTION_TOLERANCE_M``. Midblock locations aren't matched.

    Returns ``location_row``, ``centreline_intersection_id``, ``match_method``
    (``centreline_id`` | ``nearest``), ``match_distance_m``,
    ``nearest_distance_m`` and ``reason`` (NULL when matched, else
    ``midblock`` | ``ambiguous`` | ``beyond_tolerance``).
    """
    tolerance = NEAREST_INTERSECTION_TOLERANCE_M
    return f"""
        WITH intersection_points AS (
            SELECT centreline_intersection_id, {projected("location")} AS xy
            FROM {intersections}
        ),
        by_id AS (
            SELECT location_row, centreline_intersection_id,
                ST_Distance(l.xy, x.xy) AS distance_m
            FROM {locations} AS l
            JOIN intersection_points AS x
                ON x.centreline_intersection_id = l.centreline_id
            WHERE NOT l.midblock
        ),
        -- shortcut: a cross join with every intersection; fine for the few hundred
        -- locations without a usable ID, index it if that grows to thousands.
        nearest AS (
            SELECT location_row,
                min(ST_Distance(l.xy, x.xy)) AS nearest_distance_m,
                count(*) FILTER (ST_Distance(l.xy, x.xy) <= {tolerance}) AS within,
                arg_min(x.centreline_intersection_id, ST_Distance(l.xy, x.xy))
                    AS nearest_id
            FROM {locations} AS l, intersection_points AS x
            WHERE NOT l.midblock
                AND location_row NOT IN (SELECT location_row FROM by_id)
            GROUP BY location_row
        )
        SELECT l.location_row,
            coalesce(b.centreline_intersection_id,
                CASE WHEN n.within = 1 THEN n.nearest_id END)
                AS centreline_intersection_id,
            CASE WHEN b.location_row IS NOT NULL THEN 'centreline_id'
                WHEN n.within = 1 THEN 'nearest' END AS match_method,
            coalesce(b.distance_m,
                CASE WHEN n.within = 1 THEN n.nearest_distance_m END)
                AS match_distance_m,
            n.nearest_distance_m,
            CASE WHEN l.midblock THEN 'midblock'
                WHEN b.location_row IS NOT NULL OR n.within = 1 THEN NULL
                WHEN n.within > 1 THEN 'ambiguous'
                ELSE 'beyond_tolerance' END AS reason
        FROM {locations} AS l
        LEFT JOIN by_id AS b USING (location_row)
        LEFT JOIN nearest AS n USING (location_row)
        """


def build_signals_mart(
    con: duckdb.DuckDBPyConnection, staged_dir: Path, marts_dir: Path, study_area: Path
) -> Path:
    """Signals with adaptive and in-Study-Area flags and their Centreline
    intersection.

    A signal's NODE_ID is its Centreline intersection ID. Signals are matched
    with ``intersection_match_sql``; a signal is midblock when it has a
    ``midblock_route``. Unmatched signals keep a null
    ``centreline_intersection_id`` here and are listed, with the reason, in
    ``unmatched_signals``.
    """
    out = marts_dir / "signals.parquet"
    unmatched_out = marts_dir / "unmatched_signals.parquet"
    signals = f"read_parquet({sql_string(staged_dir / 'signals.parquet')})"
    intersections = (
        f"read_parquet({sql_string(staged_dir / 'centreline_intersections.parquet')})"
    )
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE signal_locations AS
        SELECT px AS location_row, {projected("location")} AS xy,
            centreline_intersection_id AS centreline_id,
            coalesce(midblock_route, '') <> '' AS midblock
        FROM {signals}
        """)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE signal_matches AS
        SELECT
            s.* EXCLUDE (centreline_intersection_id),
            s.centreline_intersection_id AS signal_node_id,
            m.* EXCLUDE (location_row),
            list_distinct(list_concat(
                s.provenance,
                (SELECT any_value(provenance) FROM {intersections})
            )) AS joined_provenance
        FROM {signals} AS s
        JOIN ({intersection_match_sql("signal_locations", intersections)}) AS m
            ON m.location_row = s.px
        """)
    con.execute(f"""
        COPY (
            SELECT
                px,
                location,
                signal_system,
                -- SCATS and SCOOT recompute timing every cycle (ADR-0014).
                CASE signal_system
                    WHEN 'SCATS' THEN true
                    WHEN 'SCOOT' THEN true
                    WHEN 'TransSuite' THEN false
                END AS adaptive,
                control_mode,
                activation_date,
                centreline_intersection_id,
                match_method,
                match_distance_m,
                ST_Contains({study_area_sql(study_area)}, location) AS in_study_area,
                joined_provenance AS provenance
            FROM signal_matches
            ORDER BY px
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    con.execute(f"""
        COPY (
            SELECT px, signal_node_id, reason, nearest_distance_m,
                joined_provenance AS provenance
            FROM signal_matches
            WHERE reason IS NOT NULL
            ORDER BY px
        ) TO {sql_string(unmatched_out)} (FORMAT parquet)
        """)
    return out


def build_centreline_intersections_mart(
    con: duckdb.DuckDBPyConnection, staged_dir: Path, marts_dir: Path, study_area: Path
) -> Path:
    """Centreline intersections with an in-Study-Area flag."""
    out = marts_dir / "centreline_intersections.parquet"
    con.execute(f"""
        COPY (
            SELECT
                centreline_intersection_id,
                intersection_name,
                classification,
                location,
                ST_Contains({study_area_sql(study_area)}, location) AS in_study_area,
                provenance
            FROM read_parquet(
                {sql_string(staged_dir / "centreline_intersections.parquet")}
            )
            ORDER BY centreline_intersection_id
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    return out


def build_count_locations_marts(
    con: duckdb.DuckDBPyConnection, staged_dir: Path, marts_dir: Path, study_area: Path
) -> tuple[Path, Path]:
    """TMC count locations matched to a Centreline intersection and PX number.

    A count location is a published ``(centreline_type, centreline_id)``; counts
    without a Centreline ID are each located by their own point. Locations are
    matched by Centreline ID first. Those whose ID is missing or not in the
    Intersection File fall back to the nearest intersection, but only when
    exactly one lies within ``NEAREST_INTERSECTION_TOLERANCE_M``. Every match
    records its distance. The PX number comes only from a full traffic signal:
    pedestrian-actuated signals (``PA - IPS``, ``PA - MPS``) are excluded.

    Locations that can't be matched go to ``unmatched_count_locations`` with a
    reason: ``midblock`` (the count sits on a segment), ``ambiguous`` (two or
    more intersections within tolerance) or ``beyond_tolerance``.
    """
    tmc = f"read_parquet({sql_string(staged_dir / 'tmc.parquet')})"
    intersections = (
        f"read_parquet({sql_string(staged_dir / 'centreline_intersections.parquet')})"
    )
    signals = f"read_parquet({sql_string(marts_dir / 'signals.parquet')})"
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE count_location_matches AS
        WITH counts AS (
            SELECT count_id, any_value(count_date) AS count_date,
                any_value(location_name) AS location_name,
                any_value(centreline_type) AS centreline_type,
                any_value(centreline_id) AS centreline_id,
                any_value(location) AS location,
                list_distinct(flatten(list(provenance))) AS provenance
            FROM {tmc}
            GROUP BY count_id
        ),
        locations AS (
            SELECT row_number() OVER () AS location_row, *,
                {projected("location")} AS xy,
                coalesce(centreline_type = 1, false) AS midblock
            FROM (
                SELECT centreline_type, centreline_id,
                    arg_max(location_name, count_date) AS location_name,
                    arg_max(location, count_date) AS location,
                    list_distinct(flatten(list(provenance))) AS provenance
                FROM counts
                GROUP BY centreline_type, centreline_id,
                    CASE WHEN centreline_id IS NULL THEN ST_AsWKB(location) END
            )
        ),
        full_signals AS (
            SELECT centreline_intersection_id, min(px) AS px
            FROM {signals}
            WHERE {FULL_TRAFFIC_SIGNAL}
            GROUP BY centreline_intersection_id
        ),
        matched AS (
            SELECT l.*, m.* EXCLUDE (location_row)
            FROM locations AS l
            JOIN ({intersection_match_sql("locations", intersections)}) AS m
                USING (location_row)
        )
        SELECT m.*, s.px,
            ST_Contains({study_area_sql(study_area)}, m.location) AS in_study_area,
            list_distinct(list_concat(
                m.provenance,
                (SELECT any_value(provenance) FROM {signals})
            )) AS joined_provenance
        FROM matched AS m
        LEFT JOIN full_signals AS s USING (centreline_intersection_id)
        """)
    out = marts_dir / "count_locations.parquet"
    con.execute(f"""
        COPY (
            SELECT centreline_type, centreline_id, location_name, location,
                in_study_area, centreline_intersection_id, px, match_method,
                match_distance_m, joined_provenance AS provenance
            FROM count_location_matches
            WHERE reason IS NULL
            ORDER BY centreline_type, centreline_id, location_name
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    unmatched_out = marts_dir / "unmatched_count_locations.parquet"
    con.execute(f"""
        COPY (
            SELECT centreline_type, centreline_id, location_name, location,
                in_study_area, reason, nearest_distance_m,
                joined_provenance AS provenance
            FROM count_location_matches
            WHERE reason IS NOT NULL
            ORDER BY centreline_type, centreline_id, location_name
        ) TO {sql_string(unmatched_out)} (FORMAT parquet)
        """)
    return out, unmatched_out


TURNING_VOLUME_KEYS = (
    "count_id, count_date, location_name, centreline_type, centreline_id, "
    "centreline_intersection_id, px"
)


def load_layout_events(
    con: duckdb.DuckDBPyConnection, staged_dir: Path, events: list[LayoutEvent]
) -> None:
    """The layout history as a temp table, one row per event and intersection.

    Raises BuildError if an event names an intersection not in the Centreline.
    """
    con.execute("""
        CREATE OR REPLACE TEMP TABLE layout_events (
            event_id VARCHAR, kind VARCHAR, centreline_intersection_id BIGINT,
            start_date DATE, end_date DATE
        )
        """)
    rows = [
        (e.id, e.kind, i, e.start, e.end)
        for e in events
        for i in e.centreline_intersection_ids
    ]
    if rows:
        con.executemany("INSERT INTO layout_events VALUES (?, ?, ?, ?, ?)", rows)
    intersections = (
        f"read_parquet({sql_string(staged_dir / 'centreline_intersections.parquet')})"
    )
    unknown = con.execute(f"""
        SELECT event_id, centreline_intersection_id FROM layout_events
        WHERE centreline_intersection_id NOT IN (
            SELECT centreline_intersection_id FROM {intersections}
        )
        ORDER BY ALL
        """).fetchall()
    if unknown:
        listed = ", ".join(f"{event} ({cid})" for event, cid in unknown)
        raise BuildError(
            f"layout history names Centreline intersection(s) not in the "
            f"Intersection File: {listed}"
        )


def build_turning_volumes_marts(
    con: duckdb.DuckDBPyConnection,
    staged_dir: Path,
    marts_dir: Path,
    study_area: Path,
    events: list[LayoutEvent],
) -> tuple[Path, Path]:
    """Motor-vehicle (cars + truck + bus) turning volumes from every TMC, at
    15-minute and clock-hour resolution, each count flagged for the Study Area.
    ``truck_volume`` and ``bus_volume`` are the parts of ``volume`` that were
    trucks and buses.

    Each count is tagged against the layout history at its matched
    intersection (ADR-0013): ``layout_period`` is the number of layout changes
    that started on or before the count date, ``during_construction`` whether a
    Construction Period covered the count date (both ends inclusive), and
    ``current_layout`` whether no layout change came after it. At intersections
    with no events, ``layout_history_known`` is false and the other three are
    null: the history is unknown, not assumed unchanged.

    8-hour counts have gaps, so some clock hours are only partly counted. Hourly
    rows keep those hours: ``volume`` is the sum of the bins actually counted,
    ``bins_counted`` says how many of the four there were, and ``is_full_hour``
    is true only when all four were. Filter on it for true hourly volumes.
    """
    load_layout_events(con, staged_dir, events)
    staged = f"read_parquet({sql_string(staged_dir / 'tmc.parquet')})"
    volumes_15min = marts_dir / "turning_volumes_15min.parquet"
    con.execute(f"""
        COPY (
            WITH count_locations AS (
                SELECT centreline_type, centreline_id, location,
                    centreline_intersection_id, px, provenance
                FROM read_parquet([
                    {sql_string(marts_dir / "count_locations.parquet")},
                    {sql_string(marts_dir / "unmatched_count_locations.parquet")}
                ], union_by_name = true)
            ),
            counts AS (
                -- One point-in-polygon test and location match per count.
                SELECT c.count_id, c.count_date AS counted_on,
                    l.centreline_intersection_id, l.px,
                    ST_Contains({study_area_sql(study_area)}, c.location)
                        AS in_study_area,
                    l.provenance AS location_provenance
                FROM (
                    SELECT DISTINCT count_id, count_date, centreline_type,
                        centreline_id, location
                    FROM {staged}
                ) AS c
                JOIN count_locations AS l
                    ON c.centreline_type IS NOT DISTINCT FROM l.centreline_type
                    AND c.centreline_id IS NOT DISTINCT FROM l.centreline_id
                    -- Counts without a Centreline ID are located by their point.
                    AND (c.centreline_id IS NOT NULL
                        OR ST_Equals(c.location, l.location))
            ),
            layout_tags AS (
                SELECT c.count_id,
                    count(e.kind) > 0 AS layout_history_known,
                    CASE WHEN count(e.kind) > 0 THEN CAST(count(*) FILTER (
                        e.kind = 'layout_change' AND e.start_date <= c.counted_on
                    ) AS INTEGER) END AS layout_period,
                    CASE WHEN count(e.kind) > 0 THEN coalesce(bool_or(
                        e.kind = 'construction' AND e.start_date <= c.counted_on
                        AND (e.end_date IS NULL OR c.counted_on <= e.end_date)
                    ), false) END AS during_construction,
                    CASE WHEN count(e.kind) > 0 THEN count(*) FILTER (
                        e.kind = 'layout_change' AND e.start_date > c.counted_on
                    ) = 0 END AS current_layout
                FROM counts AS c
                LEFT JOIN layout_events AS e USING (centreline_intersection_id)
                GROUP BY c.count_id
            )
            SELECT
                count_id, count_date, location_name, centreline_type, centreline_id,
                any_value(counts.centreline_intersection_id)
                    AS centreline_intersection_id,
                any_value(counts.px) AS px,
                any_value(location) AS location,
                any_value(in_study_area) AS in_study_area,
                bin_start,
                bin_end,
                approach,
                movement,
                CAST(sum(volume) AS INTEGER) AS volume,
                CAST(sum(volume) FILTER (mode = 'truck') AS INTEGER) AS truck_volume,
                CAST(sum(volume) FILTER (mode = 'bus') AS INTEGER) AS bus_volume,
                any_value(layout_period) AS layout_period,
                any_value(during_construction) AS during_construction,
                any_value(current_layout) AS current_layout,
                any_value(layout_history_known) AS layout_history_known,
                list_distinct(list_concat(
                    any_value(provenance), any_value(location_provenance)
                )) AS provenance  -- one count = one source file
            FROM {staged}
            JOIN counts USING (count_id)
            JOIN layout_tags USING (count_id)
            WHERE mode IN ('cars', 'truck', 'bus')
            GROUP BY ALL
        ) TO {sql_string(volumes_15min)} (FORMAT parquet)
        """)
    hourly = marts_dir / "turning_volumes_hourly.parquet"
    con.execute(f"""
        COPY (
            SELECT
                {TURNING_VOLUME_KEYS},
                any_value(location) AS location,
                any_value(in_study_area) AS in_study_area,
                date_trunc('hour', bin_start) AS hour_start,
                approach,
                movement,
                CAST(sum(volume) AS INTEGER) AS volume,
                CAST(sum(truck_volume) AS INTEGER) AS truck_volume,
                CAST(sum(bus_volume) AS INTEGER) AS bus_volume,
                CAST(count(DISTINCT bin_start) AS INTEGER) AS bins_counted,
                count(DISTINCT bin_start) = 4 AS is_full_hour,
                any_value(layout_period) AS layout_period,
                any_value(during_construction) AS during_construction,
                any_value(current_layout) AS current_layout,
                any_value(layout_history_known) AS layout_history_known,
                any_value(provenance) AS provenance  -- one count = one source file
            FROM read_parquet({sql_string(volumes_15min)})
            GROUP BY ALL
        ) TO {sql_string(hourly)} (FORMAT parquet)
        """)
    return volumes_15min, hourly


LAYOUT_ASSUMED_MAX_AGE_YEARS = 5
"""How old, before the newest count in the data, a signal's latest count may be
for screening to assume its layout is unchanged (issue #8)."""


def add_screening_fields(con: duckdb.DuckDBPyConnection, marts_dir: Path) -> Path:
    """Add the Simulation Area screening fields (ADR-0014) to the signals mart.

    ``latest_current_layout_count_date`` is the date of the most recent TMC at
    the signal's intersection with ``current_layout`` true, or null.
    ``layout_assumed`` is true when the intersection has no layout history and
    its latest TMC is no more than ``LAYOUT_ASSUMED_MAX_AGE_YEARS`` before the
    newest count date in the data, so the same data always screens the same.
    """
    signals = marts_dir / "signals.parquet"
    volumes = f"read_parquet({sql_string(marts_dir / 'turning_volumes_15min.parquet')})"
    count_locations = (
        f"read_parquet({sql_string(marts_dir / 'count_locations.parquet')})"
    )
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE screened_signals AS
        WITH counts AS (
            SELECT DISTINCT count_id, count_date, centreline_intersection_id,
                current_layout, layout_history_known
            FROM {volumes}
            WHERE centreline_intersection_id IS NOT NULL
        ),
        by_intersection AS (
            SELECT centreline_intersection_id,
                max(count_date) FILTER (current_layout)
                    AS latest_current_layout_count_date,
                NOT bool_or(layout_history_known) AND max(count_date)
                    >= (SELECT max(count_date) FROM {volumes})
                    - INTERVAL {LAYOUT_ASSUMED_MAX_AGE_YEARS} YEAR
                    AS layout_assumed
            FROM counts
            GROUP BY centreline_intersection_id
        )
        SELECT s.* EXCLUDE (provenance),
            b.latest_current_layout_count_date,
            coalesce(b.layout_assumed, false) AS layout_assumed,
            list_distinct(list_concat(s.provenance, (
                SELECT list_distinct(flatten(list(provenance))) FROM {count_locations}
            ))) AS provenance
        FROM read_parquet({sql_string(signals)}) AS s
        LEFT JOIN by_intersection AS b USING (centreline_intersection_id)
        ORDER BY px
        """)
    con.execute(f"COPY screened_signals TO {sql_string(signals)} (FORMAT parquet)")
    return signals


STATION_NAME = (
    "regexp_replace(stop_name, "
    "'( Station)?( -)? ((North|South|East|West)bound|Subway|LRT) Platform.*$', '')"
)
"""A station's name from a platform stop's: ``Bloor Station - Northbound
Platform`` and ``Kennedy Station LRT Platform`` become ``Bloor`` and ``Kennedy``."""


def build_rapid_transit_stations_mart(
    con: duckdb.DuckDBPyConnection, raw_dir: Path, marts_dir: Path, dates_file: Path
) -> Path:
    """Subway and LRT stations: the stops the GTFS's Line routes call at, one
    row per line and station with its platforms averaged, plus the stations in
    the dates file that the GTFS no longer has (Line 3), which the file
    locates. Opening and closing dates come from the file; blank means open
    before the first TMC (1984) or still open.

    Raises BuildError if the file dates a station the GTFS doesn't have and
    gives no location for, since its dates would otherwise be lost.
    """
    raw = latest(raw_dir, TTC_GTFS, TTC_GTFS_ZIP)
    out = marts_dir / "rapid_transit_stations.parquet"
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(raw.path) as archive:
            for name in ("routes.txt", "trips.txt", "stop_times.txt", "stops.txt"):
                (Path(tmp) / name).write_bytes(archive.read(name))
        gtfs = {
            name: f"read_csv({sql_string(Path(tmp) / f'{name}.txt')}, "
            "header = true, all_varchar = true)"
            for name in ("routes", "trips", "stop_times", "stops")
        }
        dates = (
            f"read_csv({sql_string(dates_file)}, header = true, "
            "columns = {'line': 'INTEGER', 'station': 'VARCHAR', 'opened': 'DATE', "
            "'closed': 'DATE', 'longitude': 'DOUBLE', 'latitude': 'DOUBLE', "
            "'source': 'VARCHAR'})"
        )
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE gtfs_stations AS
            WITH lines AS (
                SELECT route_id, CAST(route_short_name AS INTEGER) AS line
                FROM {gtfs["routes"]} WHERE route_long_name LIKE 'Line %'
            ),
            called AS (
                SELECT DISTINCT l.line, st.stop_id
                FROM {gtfs["trips"]} AS t
                JOIN lines AS l USING (route_id)
                JOIN {gtfs["stop_times"]} AS st USING (trip_id)
            )
            SELECT c.line, {STATION_NAME} AS station,
                avg(CAST(s.stop_lon AS DOUBLE)) AS longitude,
                avg(CAST(s.stop_lat AS DOUBLE)) AS latitude
            FROM called AS c JOIN {gtfs["stops"]} AS s USING (stop_id)
            GROUP BY ALL
            """)
        unknown = con.execute(f"""
            SELECT d.line, d.station FROM {dates} AS d
            ANTI JOIN gtfs_stations AS g USING (line, station)
            WHERE d.longitude IS NULL OR d.latitude IS NULL
            """).fetchall()
        if unknown:
            names = ", ".join(f"Line {line} {station}" for line, station in unknown)
            raise BuildError(
                f"{dates_file} dates station(s) the TTC GTFS ({raw.path}) doesn't "
                f"have and gives no location for: {names}. Check for a rename."
            )
        con.execute(f"""
            COPY (
                SELECT line, station,
                    coalesce(g.longitude, d.longitude) AS longitude,
                    coalesce(g.latitude, d.latitude) AS latitude,
                    d.opened, d.closed,
                    {provenance_sql(raw)} AS provenance
                FROM gtfs_stations AS g
                FULL JOIN {dates} AS d USING (line, station)
                ORDER BY line, station
            ) TO {sql_string(out)} (FORMAT parquet)
            """)
    return out
