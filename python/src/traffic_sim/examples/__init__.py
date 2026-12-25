"""The Volume Model's examples (issue #14): one row per usable hourly movement.

``examples`` reads the marts (and the staged Centreline segments) that ``build``
wrote and writes ``examples.parquet`` and ``examples_dropped.csv``. It filters
the hourly turning volumes (``FILTERS``) and joins each feature group's piece
to them in one query. Each group is a module of this package that registers
its relations on the connection and gives its CTEs:

- ``road_class``: road classes, leg count and signal (issue #14);
- ``calendar``: peak hours, the pandemic period, holidays and school days
  (issue #35);
- ``history``: the previous count and last volume (issues #14 and #20);
- ``street_neighbours``: same-street neighbour volumes (issue #20);
- ``transit``: rapid-transit distance (issue #20);
- ``through_routes``: through-route strength (issue #20);
- ``area_trend``: the area trend and growth (issue #33);
- ``lanes``: lanes and effective lanes (issue #31);
- ``one_way``: one-way approach and exit legs (issue #29);
- ``turn_restrictions``: turn bans and right on red (issue #30);
- ``turn_graph``: the turn graph's movement features (issue #32);
- ``access_spacing``: expressway access and signal spacing (issue #34);
- ``ttc_frequency``: scheduled TTC bus and streetcar trips (issue #46);
- ``bike_lanes``: the approach's bike facility type (issue #47);
- ``businesses``: businesses within 500 m (issue #43);
- ``floor_space``: building floor space within 500 m (issue #44);
- ``trip_generators``: trip-generator impact nearby (issue #42);
- ``population``: people in the touching census blocks and their density
  (issue #45);
- ``weather``: temperature, rain or snow falling, rain amount and snow on the
  ground, citywide for the count's hour (issue #48);
- ``midblock``: vehicles counted between intersections on the approach's and
  the exit's street (issue #56).

The point-in-time features use only what was known before the count date D:
on a count dated D, the same-street neighbour volume, the last volume and the
area trend come from counts before D, the rapid-transit distance from stations
open on D, the trip-generator features from places open on D, the signal
spacing from signals activated before D, the turn restrictions and turn graph
from restrictions known before D, the bike facility from bikeways installed
(and last changed) before D's year, the business count from the latest
OpenStreetMap January 1 snapshot on or before D (blank before the first, in
2014), the floor space from the latest 3D Massing snapshot of D's year or
before (blank before 2016), and the population from the latest census taken on
or before D (blank before May 2011). The through-route, one-way and ramp
features come from today's Centreline, and the lane features from today's
OpenStreetMap. The weather is the count's own hour. The midblock volumes come
from midblock counts that ended before D.
"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from traffic_sim import pipeline
from traffic_sim.compass import exit_side_sql
from traffic_sim.examples.access_spacing import (
    next_signal_cte,
    ramp_tables,
    signal_spacing_tables,
)
from traffic_sim.examples.area_trend import area_trend_ctes, area_trend_tables
from traffic_sim.examples.bike_lanes import (
    BIKE_FACILITY_TYPES_FILE,
    CYCLING_NETWORK,
    bike_facility_sql,
    bike_lane_tables,
    bike_lanes_cte,
)
from traffic_sim.examples.businesses import (
    BUSINESSES,
    business_tables,
    businesses_cte,
)
from traffic_sim.examples.calendar import (
    PANDEMIC,
    PANDEMIC_END,
    PANDEMIC_START,
    PEAK,
    SCHOOL_CALENDAR_FILE,
    SCHOOL_CLOSURES_FILE,
    calendar_tables,
    easter,
    monday_holidays,
    nth_monday,
    ontario_holidays,
    school_cte,
)
from traffic_sim.examples.floor_space import (
    MASSING,
    floor_space_ctes,
    floor_space_tables,
)
from traffic_sim.examples.history import (
    has_history,
    last_volume_cte,
    previous_count_ctes,
)
from traffic_sim.examples.lanes import (
    EFFECTIVE_LANES,
    LANE_DEFAULTS_FILE,
    RUSH_HOUR_FILE,
    defaults_cte,
    lane_tables,
)
from traffic_sim.examples.midblock import (
    MIDBLOCK,
    midblock_cte,
    midblock_tables,
)
from traffic_sim.examples.one_way import one_way_tables
from traffic_sim.examples.population import (
    CENSUS_BLOCKS,
    population_cte,
    population_tables,
)
from traffic_sim.examples.road_class import (
    ROAD_CLASS_GROUP,
    SIGNALIZED,
    road_class_ctes,
)
from traffic_sim.examples.street_neighbours import (
    neighbour_cte,
    other_leg_columns,
    other_leg_joins,
    street_neighbour_ctes,
    street_neighbour_tables,
)
from traffic_sim.examples.through_routes import through_route_tables
from traffic_sim.examples.transit import transit_cte
from traffic_sim.examples.trip_generators import (
    TRIP_GENERATORS_FILE,
    trip_generator_cte,
    trip_generator_tables,
)
from traffic_sim.examples.ttc_frequency import ttc_frequency_cte
from traffic_sim.examples.turn_graph import turn_graph_tables
from traffic_sim.examples.turn_restrictions import (
    TURN_RESTRICTION_CTES,
    all_day_bans,
    turn_restriction_tables,
)
from traffic_sim.examples.weather import WEATHER, weather_cte
from traffic_sim.layout_history import load_layout_history
from traffic_sim.network_features import load_continuations, segment_ends
from traffic_sim.pipeline import REFERENCE_DIR, connect
from traffic_sim.raw import BuildError
from traffic_sim.split import load_split
from traffic_sim.staging import sql_string

__all__ = [
    "BIKE_FACILITY_TYPES_FILE",
    "CONTINUATIONS_FILE",
    "EXIT_SIDE",
    "FILTERS",
    "FIRST_SEEN",
    "LANE_DEFAULTS_FILE",
    "PANDEMIC",
    "PANDEMIC_END",
    "PANDEMIC_START",
    "PEAK",
    "ROAD_CLASS_GROUP",
    "RUSH_HOUR_FILE",
    "SCHOOL_CALENDAR_FILE",
    "SCHOOL_CLOSURES_FILE",
    "SIGNALIZED",
    "TABLES",
    "TRIP_GENERATORS_FILE",
    "easter",
    "examples",
    "monday_holidays",
    "neighbour_cte",
    "nth_monday",
    "ontario_holidays",
]

CONTINUATIONS_FILE = REFERENCE_DIR / "continuations.yaml"
"""Known through movements the stroke geometry gets wrong."""

TABLES = {
    "hourly": "marts/turning_volumes_hourly.parquet",
    "intersections": "marts/centreline_intersections.parquet",
    "signals": "marts/signals.parquet",
    "segments": "staged/centreline_segments.parquet",
    "stations": "marts/rapid_transit_stations.parquet",
    "segment_ways": "staged/osm_segment_ways.parquet",
    "ways": "staged/osm_ways.parquet",
    "osm_restrictions": "staged/osm_turn_restrictions.parquet",
    "ttc_timetables": "marts/ttc_timetables.parquet",
    "ttc_trips": "marts/ttc_trips.parquet",
}
FIRST_SEEN = "staged/osm_first_seen.parquet"  # optional: absent until history is

FILTERS = [
    # (name, SQL condition that drops the row); applied in this order, so a row
    # is counted against the first filter it fails.
    ("unmatched_intersection", "centreline_intersection_id IS NULL"),
    ("partial_hour", "NOT is_full_hour"),
    ("during_construction", "coalesce(during_construction, false)"),
    # current_layout is null when the history is unknown; those rows are kept.
    ("before_current_layout", "current_layout IS NOT DISTINCT FROM false"),
]

EXIT_SIDE = exit_side_sql()
"""A movement's exit side from its approach side (``compass.TURN_STEPS``)."""


def examples(
    data_dir: Path,
    out_dir: Path,
    split_file: Path | None = None,
    continuations: Path | None = None,
    layout_history: Path | None = None,
    school_calendar: Path | None = None,
    trip_generators: Path | None = None,
) -> dict[str, int]:
    """Write ``out_dir/examples.parquet`` and ``out_dir/examples_dropped.csv``.

    Returns the rows dropped by each filter, in ``FILTERS`` order, then the
    number of examples written under ``examples``.

    ``data_dir`` holds ``staged/`` and ``marts/`` as ``build`` leaves them.
    ``split_file`` is the split file: same-street neighbours never come from
    its location test or Confirmation Set intersections, nor from its
    validation intersections except in the ``refit_street_neighbour_*`` columns
    that the refit for the test sets uses; at its location test intersections
    the last volume is null, as if never counted. Without one (the split is
    drawn from the examples) the neighbour and last-volume columns are null.
    ``is_school_day`` is null on dates outside every school year in
    ``school_calendar``. ``layout_history`` (default: the build's) dates turn
    restrictions. ``trip_generators`` (default: the committed list) is the
    trip-generator list. Raises BuildError if a table is missing.
    """
    data_dir, out_dir = Path(data_dir), Path(out_dir)
    missing = [path for path in TABLES.values() if not (data_dir / path).is_file()]
    if missing:
        raise BuildError(
            f"missing {', '.join(missing)} under {data_dir}; run traffic-sim build"
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    t = {
        name: f"read_parquet({sql_string(data_dir / p)})" for name, p in TABLES.items()
    }
    out = out_dir / "examples.parquet"
    # Looked up at call time so tests can point the default at a fixture.
    events = load_layout_history(Path(layout_history or pipeline.LAYOUT_HISTORY_FILE))
    first_seen = data_dir / FIRST_SEEN
    weather = data_dir / WEATHER
    weather_sources = (
        f", (SELECT any_value(provenance) FROM read_parquet({sql_string(weather)}))"
        if weather.is_file()
        else ""
    )
    history_sources = (
        f", (SELECT any_value(provenance) FROM read_parquet("
        f"{sql_string(first_seen)}))"
        if first_seen.is_file()
        else ""
    )
    census_blocks = data_dir / CENSUS_BLOCKS
    if census_blocks.is_file():
        history_sources += (
            f", (SELECT list_distinct(flatten(list(provenance))) FROM "
            f"read_parquet({sql_string(census_blocks)}))"
        )
    else:
        print(f"no {CENSUS_BLOCKS}: the population columns are blank")
    massing = data_dir / MASSING
    massing_sources = (
        f", (SELECT any_value(provenance) FROM read_parquet({sql_string(massing)}))"
        if massing.is_file()
        else ""
    )
    # Optional like the snapshots: absent until the Cycling Network is fetched,
    # and then bike_facility is null.
    cycling_network = data_dir / CYCLING_NETWORK
    if cycling_network.is_file():
        bike_sources = (
            f", (SELECT any_value(provenance) FROM read_parquet("
            f"{sql_string(cycling_network)}))"
        )
    else:
        print(f"no {CYCLING_NETWORK}: bike_facility is null")
        bike_sources = ""
    midblock = data_dir / MIDBLOCK
    midblock_sources = (
        f", (SELECT any_value(provenance) FROM read_parquet({sql_string(midblock)}))"
        if midblock.is_file()
        else ""
    )
    with connect() as con:
        turn_restriction_tables(con, data_dir / "staged", events)
        ends = segment_ends(con, t["segments"])
        # Looked up at call time so tests can point the defaults at fixtures.
        known = load_continuations(continuations or CONTINUATIONS_FILE)
        through_route_tables(con, ends, known)
        lane_tables(con, t, RUSH_HOUR_FILE)
        bike_lane_tables(
            con,
            t["segments"],
            cycling_network if bike_sources else None,
            BIKE_FACILITY_TYPES_FILE,
        )
        ramp_tables(con, t["segments"], ends)
        [(first, last)] = con.execute(
            f"SELECT year(min(count_date)), year(max(count_date)) FROM {t['hourly']}"
        ).fetchall()
        calendar_tables(con, range(first or 1, (last or 0) + 1))
        one_way_tables(con, ends)
        trip_generator_tables(con, trip_generators or TRIP_GENERATORS_FILE)
        counted = {
            row[0]
            for row in con.execute(
                f"""SELECT DISTINCT centreline_intersection_id
                FROM {t["hourly"]} WHERE centreline_intersection_id IS NOT NULL"""
            ).fetchall()
        }
        turn_graph_tables(
            con, t, ends, known, all_day_bans(con), counted, date(last or 1, 12, 31)
        )
        # Selection's neighbours skip validation intersections too, so
        # validation rehearses the location test; the refit_ neighbours and the
        # lag don't, since the refit for the test sets learns from validation's
        # counts (selection blanks the lag: quantile_lightgbm.blank_history).
        split = load_split(split_file) if split_file else None
        never_counted = set(split.location_test_ids) if split else set()
        held_out = set(never_counted)
        if split and split.confirmation:  # never in a fit (issue #27)
            held_out |= set(split.confirmation.ids)
        allowed = counted - held_out if split else set()
        validation = ", ".join(map(str, split.validation_ids if split else []))
        history = has_history(never_counted, split is not None)
        street_neighbour_tables(con, ends, counted, allowed)
        signal_spacing_tables(con, t["signals"], ends, counted)
        # The area trend never reads validation intersections (issue #33).
        trend_allowed = allowed - set(split.validation_ids) if split else set()
        area_trend_tables(con, ends, counted, trend_allowed)
        population_tables(con, data_dir, t["intersections"], t["hourly"])
        floor_space_tables(con, data_dir)
        business_tables(con, data_dir)
        midblock_tables(con, data_dir, ends, counted)
        dropped = []
        failed: list[str] = []
        for name, condition in FILTERS:
            [(rows,)] = con.execute(f"""
                SELECT count(*) FROM {t["hourly"]}
                WHERE ({condition}) AND NOT ({" OR ".join(failed) or "false"})
                """).fetchall()
            dropped.append((name, rows))
            failed.append(f"({condition})")
        # The hourly rows carry their TMC file and the Intersection File; the
        # features add the Centreline segments and the signals.
        businesses = data_dir / BUSINESSES
        business_sources = (
            f", (SELECT list_distinct(flatten(list(DISTINCT provenance))) "
            f"FROM read_parquet({sql_string(businesses)}))"
            if businesses.is_file()
            else ""
        )
        sources_sql = f"""
            SELECT list_distinct(list_concat(
                (SELECT any_value(provenance) FROM {t["segments"]}),
                (SELECT any_value(provenance) FROM {t["signals"]}),
                (SELECT any_value(provenance) FROM {t["stations"]}),
                (SELECT any_value(provenance) FROM {t["segment_ways"]}),
                (SELECT any_value(provenance) FROM {t["osm_restrictions"]}),
                (SELECT flatten(list(provenance)) FROM {t["ttc_timetables"]})
                {history_sources}
                {massing_sources}
                {bike_sources}
                {business_sources}
                {weather_sources}
                {midblock_sources}
            )) AS provenance
            """
        [(sources,)] = con.execute(sources_sql).fetchall()
        provenance = "; ".join(
            f"{s['dataset']} {s['download_date']}"
            for s in sorted(sources, key=lambda s: s["dataset"])
        )
        con.execute(f"""
            COPY (
                WITH usable AS (
                    SELECT *, {EXIT_SIDE} AS exit_side
                    FROM {t["hourly"]} WHERE NOT ({" OR ".join(failed)})
                ),
                {road_class_ctes(t["segments"])},
                {previous_count_ctes(t["hourly"])},
                {street_neighbour_ctes(t["hourly"], validation)},
                {last_volume_cte(t["hourly"], history)},
                {area_trend_ctes(t["hourly"], history)},
                {transit_cte(t["intersections"], t["stations"])},
                {ttc_frequency_cte(t["ttc_timetables"], t["ttc_trips"])},
                {trip_generator_cte(t["intersections"])},
                {TURN_RESTRICTION_CTES},
                {defaults_cte()},
                {next_signal_cte(t["signals"])},
                {school_cte(school_calendar or SCHOOL_CALENDAR_FILE)},
                {population_cte()},
                {floor_space_ctes(t["intersections"])},
                {bike_lanes_cte()},
                {businesses_cte(t["intersections"])},
                {weather_cte(
                    f"read_parquet({sql_string(weather)})"
                    if weather.is_file() else None
                )},
                {midblock_cte()},
                extra AS ({sources_sql})
                SELECT h.count_id, h.count_date, h.centreline_intersection_id,
                    h.in_study_area,
                    CAST(hour(h.hour_start) AS INTEGER) AS hour,
                    CAST(isodow(h.count_date) AS INTEGER) AS day_of_week,
                    CAST(month(h.count_date) AS INTEGER) AS month,
                    CAST(year(h.count_date) AS INTEGER) AS year,
                    {PEAK} AS is_peak,
                    {PANDEMIC} AS pandemic_period,
                    h.count_date IN (SELECT day FROM holidays) AS is_holiday,
                    sc.is_school_day,
                    h.approach, h.movement,
                    r.highest_road_class, r.lowest_road_class, r.leg_count,
                    {ROAD_CLASS_GROUP} AS road_class_group,
                    s.signal_system, s.control_mode,
                    {SIGNALIZED} AS is_signalized,
                    ST_X(i.location) AS longitude, ST_Y(i.location) AS latitude,
                    date_diff('day', p.previous_count_date, h.count_date) / 365.25
                        AS years_since_last_count,
                    n.volume AS street_neighbour_volume,
                    n.distance_km AS street_neighbour_km,
                    tr.rapid_transit_km,
                    gen.trip_generator_impact_500m,
                    gen.trip_generator_impact_2km,
                    gen.major_trip_generator_km,
                    l.last_volume, l.years_since_last_volume,
                    g.area_trend, l.last_volume * g.area_trend
                        AS growth_adjusted_last_volume,
                    rg.recent_area_trend,
                    -- Sources of the point-in-time features, for the leak audit.
                    n.neighbour_id AS street_neighbour_id,
                    n.neighbour_count_date AS street_neighbour_count_date,
                    rn.volume AS refit_street_neighbour_volume,
                    rn.distance_km AS refit_street_neighbour_km,
                    rn.neighbour_id AS refit_street_neighbour_id,
                    rn.neighbour_count_date AS refit_street_neighbour_count_date,
                    {other_leg_columns()},
                    l.last_volume_count_date,
                    g.area_trend_source_date, g.area_trend_neighbour_ids,
                    rg.recent_area_trend_source_date,
                    rg.recent_area_trend_neighbour_ids,
                    net.through_route_km, net.crossing_route_km, net.betweenness,
                    ln.approach_lanes, ln.through_lanes, ln.left_turn_lanes,
                    ln.right_turn_lanes,
                    {EFFECTIVE_LANES} AS effective_lanes,
                    CASE WHEN ln.approach_lanes IS NULL THEN 'default' ELSE 'osm' END
                        AS lanes_source,
                    coalesce(ln.parking_source, 'default') AS parking_source,
                    ramp.expressway_ramp_km, ns.next_signal_km,
                    ns.next_signal_activated,
                    -- Today's Centreline: unknown before a layout change there
                    -- (such rows are dropped by now, but the rule stays here).
                    CASE WHEN h.current_layout IS DISTINCT FROM false
                        THEN ow_a.one_way END AS approach_one_way,
                    CASE WHEN h.current_layout IS DISTINCT FROM false
                        THEN ow_x.one_way END AS exit_one_way,
                    -- No restriction names the movement: allowed.
                    CASE WHEN tb.count_date IS NULL THEN false
                        ELSE tb.turn_banned END AS turn_banned,
                    tb.turn_restriction_id, tb.turn_restriction_known_from,
                    -- The ban's relation leaves or joins a slip lane or ramp.
                    CASE WHEN tb.count_date IS NULL THEN false
                        WHEN tb.turn_banned IS NOT NULL THEN tb.turn_banned
                            AND tb.turn_restriction_via_slip_lane
                        END AS turn_banned_via_slip_lane,
                    -- The ban's relation is at a divided road (a heuristic).
                    CASE WHEN tb.count_date IS NULL THEN false
                        WHEN tb.turn_banned IS NOT NULL THEN tb.turn_banned
                            AND tb.turn_restriction_at_divided_road
                        END AS turn_banned_at_divided_road,
                    -- No on-red rule names the movement: none applies.
                    CASE WHEN rr.count_date IS NULL THEN false
                        ELSE rr.right_on_red_banned END AS right_on_red_banned,
                    rr.right_on_red_restriction_id,
                    rr.right_on_red_restriction_known_from,
                    tg.onward_route_km, tg.movement_betweenness,
                    tg.movement_betweenness_time, tg.turn_graph_known_from,
                    ttc.ttc_surface_trips, ttc.ttc_timetable_date,
                    pop.census_block_population, pop.census_block_density,
                    pop.census_year,
                    fs.floor_space_500m_m2,
                    fs.snapshot_date AS floor_space_snapshot_date,
                    {bike_facility_sql(bool(bike_sources))} AS bike_facility,
                    bl.known_from AS bike_facility_known_from,
                    bz.businesses_500m, bz.businesses_snapshot_date,
                    w.temperature_c, w.rain_or_snow_falling, w.rain_mm,
                    w.snow_on_ground_cm,
                    mb_a.volume AS midblock_approach_volume,
                    mb_a.distance_km AS midblock_approach_km,
                    mb_a.years AS midblock_approach_years,
                    mb_a.last_day AS midblock_approach_count_date,
                    mb_x.volume AS midblock_exit_volume,
                    mb_x.distance_km AS midblock_exit_km,
                    mb_x.years AS midblock_exit_years,
                    mb_x.last_day AS midblock_exit_count_date,
                    h.layout_history_known,
                    h.volume,
                    list_distinct(list_concat(h.provenance, extra.provenance))
                        AS provenance
                FROM usable AS h
                CROSS JOIN extra
                LEFT JOIN by_intersection AS r
                    ON r.centreline_intersection_id = h.centreline_intersection_id
                -- px is the intersection's full traffic signal (count_locations).
                LEFT JOIN {t["signals"]} AS s ON s.px = h.px
                LEFT JOIN {t["intersections"]} AS i
                    ON i.centreline_intersection_id = h.centreline_intersection_id
                LEFT JOIN previous AS p
                    ON p.centreline_intersection_id = h.centreline_intersection_id
                    AND p.count_date = h.count_date
                LEFT JOIN neighbour AS n
                    ON n.centreline_intersection_id = h.centreline_intersection_id
                    AND n.count_date = h.count_date
                    AND n.hour = hour(h.hour_start) AND n.approach = h.approach
                LEFT JOIN refit_neighbour AS rn
                    ON rn.centreline_intersection_id = h.centreline_intersection_id
                    AND rn.count_date = h.count_date
                    AND rn.hour = hour(h.hour_start) AND rn.approach = h.approach
                {other_leg_joins()}
                LEFT JOIN last AS l
                    ON l.centreline_intersection_id = h.centreline_intersection_id
                    AND l.count_date = h.count_date
                    AND l.clock = h.hour_start::TIME
                    AND l.approach = h.approach AND l.movement = h.movement
                LEFT JOIN transit AS tr
                    ON tr.centreline_intersection_id = h.centreline_intersection_id
                    AND tr.count_date = h.count_date
                LEFT JOIN trip_generators AS gen
                    ON gen.centreline_intersection_id
                        = h.centreline_intersection_id
                    AND gen.count_date = h.count_date
                LEFT JOIN school AS sc ON sc.count_date = h.count_date
                LEFT JOIN ttc_frequency AS ttc
                    ON ttc.centreline_intersection_id = h.centreline_intersection_id
                    AND ttc.count_date = h.count_date
                    AND ttc.hour = hour(h.hour_start)
                LEFT JOIN trend AS g
                    ON g.centreline_intersection_id = h.centreline_intersection_id
                    AND g.count_date = h.count_date
                LEFT JOIN recent_trend AS rg
                    ON rg.centreline_intersection_id = h.centreline_intersection_id
                    AND rg.count_date = h.count_date
                LEFT JOIN network AS net
                    ON net.centreline_intersection_id = h.centreline_intersection_id
                LEFT JOIN lanes AS ln
                    ON ln.centreline_intersection_id = h.centreline_intersection_id
                    AND ln.approach = h.approach
                -- No leg on the approach's side: the biggest road there.
                LEFT JOIN defaults AS d
                    ON d.road_class = coalesce(ln.road_class, r.highest_road_class)
                LEFT JOIN next_signal AS ns
                    ON ns.centreline_intersection_id = h.centreline_intersection_id
                    AND ns.count_date = h.count_date AND ns.approach = h.approach
                LEFT JOIN ramps AS ramp
                    ON ramp.centreline_intersection_id = h.centreline_intersection_id
                LEFT JOIN one_way AS ow_a
                    ON ow_a.centreline_intersection_id = h.centreline_intersection_id
                    AND ow_a.side = h.approach
                LEFT JOIN one_way AS ow_x
                    ON ow_x.centreline_intersection_id = h.centreline_intersection_id
                    AND ow_x.side = h.exit_side
                LEFT JOIN turn_dated AS tb
                    ON tb.centreline_intersection_id = h.centreline_intersection_id
                    AND tb.count_date = h.count_date
                    AND tb.hour_start = h.hour_start
                    AND tb.approach = h.approach AND tb.movement = h.movement
                LEFT JOIN on_red_dated AS rr
                    ON rr.centreline_intersection_id = h.centreline_intersection_id
                    AND rr.count_date = h.count_date
                    AND rr.hour_start = h.hour_start
                    AND rr.approach = h.approach AND rr.movement = h.movement
                LEFT JOIN population AS pop
                    ON pop.centreline_intersection_id = h.centreline_intersection_id
                    AND pop.count_date = h.count_date
                LEFT JOIN businesses AS bz
                    ON bz.centreline_intersection_id = h.centreline_intersection_id
                    AND bz.count_date = h.count_date
                -- The graph of the restrictions known before the count date.
                LEFT JOIN turns AS tg
                    ON tg.centreline_intersection_id = h.centreline_intersection_id
                    AND tg.approach = h.approach AND tg.movement = h.movement
                    AND h.count_date > tg.after AND h.count_date <= tg.until
                LEFT JOIN floor_space AS fs
                    ON fs.centreline_intersection_id = h.centreline_intersection_id
                    AND fs.count_date = h.count_date
                LEFT JOIN bike_lanes AS bl
                    ON bl.centreline_intersection_id = h.centreline_intersection_id
                    AND bl.count_date = h.count_date AND bl.approach = h.approach
                LEFT JOIN weather AS w ON w.hour_start = h.hour_start
                LEFT JOIN midblock AS mb_a
                    ON mb_a.centreline_intersection_id = h.centreline_intersection_id
                    AND mb_a.count_date = h.count_date
                    AND mb_a.hour = hour(h.hour_start)
                    AND mb_a.side = h.approach AND mb_a.towards
                LEFT JOIN midblock AS mb_x
                    ON mb_x.centreline_intersection_id = h.centreline_intersection_id
                    AND mb_x.count_date = h.count_date
                    AND mb_x.hour = hour(h.hour_start)
                    AND mb_x.side = h.exit_side AND NOT mb_x.towards
                ORDER BY h.count_id, h.hour_start, h.approach, h.movement
            ) TO {sql_string(out)} (FORMAT parquet)
            """)
        [(written,)] = con.execute(
            f"SELECT count(*) FROM read_parquet({sql_string(out)})"
        ).fetchall()
    with (out_dir / "examples_dropped.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.writer(handle)
        writer.writerow(["filter", "rows_dropped", "provenance"])
        writer.writerows((*row, provenance) for row in dropped)
    return {**dict(dropped), "examples": written}
