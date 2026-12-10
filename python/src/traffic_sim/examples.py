"""The Volume Model's examples (issue #14): one row per usable hourly movement.

``examples`` reads the marts (and the staged Centreline segments) that ``build``
wrote and writes ``examples.parquet`` and ``examples_dropped.csv``.

Issue #20's features are point-in-time: on a count dated D, the same-street
neighbour volume and the last volume come from counts before D, and the
rapid-transit distance from stations open on D. The through-route features
come from today's Centreline (see ``network_features``), and the lane
features from today's OpenStreetMap (see ``lanes``).

Issue #33's area trend is point-in-time too. A neighbour's change is its
count volume over an earlier count's, summed over the (hour, approach,
movement) cells both counted, full hours outside construction; neighbours
are counted intersections within 2 km by road (``road_neighbours``), never
held out. With at least 3 neighbours, the median change:

- ``area_trend``: from each neighbour's latest count before D, back to its count
  nearest this intersection's last count before D and within a year of it.
  ``growth_adjusted_last_volume`` is ``last_volume`` times it. Both are history,
  null where the last volume is (location test intersections).
- ``recent_area_trend``: from the same latest count back to the neighbour's
  count before it, so never-counted intersections have it too.

Issue #34's features: ``expressway_ramp_km``, the road distance to the nearest
expressway access point on today's Centreline (``expressway_access``), and
``next_signal_km``, the distance up the approach's street (as for same-street
neighbours, within ``NEIGHBOUR_MAX_KM``) to the nearest signal activated before
D. The signals file lists only today's signals, so one removed before 2026 is
never seen.

Issue #30's ``turn_banned``, its slip lane and divided road flags and
``right_on_red_banned`` come from today's OpenStreetMap turn restrictions, each
unknown before the date it is known from (see ``turn_restrictions``).

Issue #32's turn graph features use the graph of the restrictions known before
the count date (see ``turn_graph``).
"""

from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path

from traffic_sim import pipeline
from traffic_sim.lanes import approach_lanes
from traffic_sim.layout_history import load_layout_history
from traffic_sim.marts import FULL_TRAFFIC_SIGNAL, ROAD_CLASS_CODES, projected
from traffic_sim.network_features import (
    expressway_access,
    load_continuations,
    one_way_legs,
    pair_ends,
    road_neighbours,
    segment_ends,
    street_neighbours,
    through_routes,
)
from traffic_sim.pipeline import REFERENCE_DIR, connect
from traffic_sim.raw import BuildError
from traffic_sim.split import load_split
from traffic_sim.staging import sql_string
from traffic_sim.turn_graph import TurnGraph, segment_speeds, turn_graph_features
from traffic_sim.turn_restrictions import (
    RIGHT_ON_RED,
    TURN_BANNED,
    restriction_tables,
)

CONTINUATIONS_FILE = REFERENCE_DIR / "continuations.yaml"
"""Known through movements the stroke geometry gets wrong."""
RUSH_HOUR_FILE = REFERENCE_DIR / "rush_hour_no_stopping.csv"
"""Researched weekday no-stopping hours from the traffic and parking by-law."""
LANE_DEFAULTS_FILE = REFERENCE_DIR / "lane_defaults_by_road_class.csv"
"""Lanes and curb parking by road class, where OSM and the by-law are silent."""
SCHOOL_CALENDAR_FILE = REFERENCE_DIR / "school_calendar.csv"
SCHOOL_CLOSURES_FILE = REFERENCE_DIR / "school_closures.csv"  # COVID-19, cited
"""TDSB school years: first and last day, winter break and March break, one
sourced row a school year (issue #35)."""

TABLES = {
    "hourly": "marts/turning_volumes_hourly.parquet",
    "intersections": "marts/centreline_intersections.parquet",
    "signals": "marts/signals.parquet",
    "segments": "staged/centreline_segments.parquet",
    "stations": "marts/rapid_transit_stations.parquet",
    "segment_ways": "staged/osm_segment_ways.parquet",
    "ways": "staged/osm_ways.parquet",
    "osm_restrictions": "staged/osm_turn_restrictions.parquet",
}
FIRST_SEEN = "staged/osm_first_seen.parquet"  # optional: absent until history is


PEAK = "isodow(h.count_date) <= 5 AND hour(h.hour_start) IN (7, 8, 9, 16, 17, 18)"
"""``is_peak``: a weekday hour starting 07:00 to 09:00 (AM peak) or 16:00 to
18:00 (PM peak)."""

# Ontario declared a provincial COVID-19 emergency on 2020-03-17 (Order in
# Council 518/2020, https://www.ontario.ca/orders-in-council/oc-5182020).
PANDEMIC_START = date(2020, 3, 17)
# Henry, 2026-12-07: traffic recovered only after 2022 (matched repeat counts
# were 0.82 to 0.91 of 2017-19 levels from 2020 to 2023). The column and the
# Model Config's default pandemic_end (model_config) both end here (#28; the
# column ended 2021-12-31 in part 1).
PANDEMIC_END = date(2022, 12, 31)
PANDEMIC = f"h.count_date BETWEEN DATE '{PANDEMIC_START}' AND DATE '{PANDEMIC_END}'"
"""``pandemic_period``: counted while COVID-19 made traffic abnormal."""

ROAD_CLASS_GROUP = """CASE
    WHEN r.highest_road_class_code < 201400 THEN 'arterial'
    WHEN r.highest_road_class_code < 201500 THEN 'collector'
    ELSE 'local' END"""
"""``road_class_group``, from the biggest road at the intersection: ``arterial``
if an expressway or arterial (or a ramp to one) meets there, else ``collector``
if a collector does, else ``local`` (local streets, laneways and the like)."""

FILTERS = [
    # (name, SQL condition that drops the row); applied in this order, so a row
    # is counted against the first filter it fails.
    ("unmatched_intersection", "centreline_intersection_id IS NULL"),
    ("partial_hour", "NOT is_full_hour"),
    ("during_construction", "coalesce(during_construction, false)"),
    # current_layout is null when the history is unknown; those rows are kept.
    ("before_current_layout", "current_layout IS NOT DISTINCT FROM false"),
]

# A movement's exit side from its approach side, as steps clockwise round NESW:
# through goes straight across, left turns one step clockwise (a southbound car
# from the N approach turning left heads east), right one step anticlockwise.
EXIT_SIDE = """'NESW'[(instr('NESW', approach) - 1
    + CASE movement WHEN 'through' THEN 2 WHEN 'left' THEN 1 ELSE 3 END) % 4 + 1]"""


def neighbour_cte(name: str, allowed: str) -> str:
    """A ``WITH`` entry: per example hour and approach, the nearest of the
    ``candidates`` meeting ``allowed`` with a count of that hour before the
    example, and its latest such count."""
    return f"""{name} AS (
        SELECT k.*, f.volume, c.distance_km, f.neighbour_id,
            f.count_date AS neighbour_count_date
        FROM (SELECT DISTINCT centreline_intersection_id, count_date,
                hour(hour_start) AS hour, approach FROM usable) AS k
        JOIN candidates AS c
            ON c.centreline_intersection_id = k.centreline_intersection_id
            AND c.side = k.approach AND {allowed}
        JOIN flow AS f
            ON f.neighbour_id = c.neighbour_id
            AND f.exit_side = c.neighbour_side
            AND f.hour = k.hour AND f.count_date < k.count_date
        QUALIFY row_number() OVER (
            PARTITION BY k.centreline_intersection_id, k.count_date,
                k.hour, k.approach
            ORDER BY c.distance_km, f.count_date DESC) = 1
    )"""


def easter(year: int) -> date:
    """Easter Sunday: the anonymous Gregorian algorithm (Meeus, 1991)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    g = (b - (b + 8) // 25 + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = h + m - 7 * ((a + 11 * h + 22 * m) // 451) + 114
    return date(year, n // 31, n % 31 + 1)


def nth_monday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(7 - first.weekday()) % 7 + 7 * (n - 1))


def monday_holidays(year: int) -> set[date]:
    """Ontario's public holidays that move with the calendar, plus Good Friday.

    Schools close on all of them that fall in the school year.
    """
    may_25 = date(year, 5, 25)
    days = {
        easter(year) - timedelta(days=2),  # Good Friday
        may_25 - timedelta(days=may_25.weekday() or 7),  # Victoria Day
        nth_monday(year, 9, 1),  # Labour Day
        nth_monday(year, 10, 2),  # Thanksgiving
    }
    if year >= 2008:
        days.add(nth_monday(year, 2, 3))  # Family Day, first held 2008-02-18
    return days


def ontario_holidays(year: int) -> set[date]:
    """Ontario's public holidays under the Employment Standards Act, 2000.

    https://www.ontario.ca/document/your-guide-employment-standards-act-0/public-holidays
    The Civic Holiday (August) and Easter Monday aren't public holidays. A
    fixed-date holiday on a weekend is also observed on the next weekday that
    isn't itself a holiday (Christmas on Saturday: Monday; Boxing Day on
    Sunday: Tuesday), as the Ontario Public Service and most employers do.
    """
    fixed = [date(year, 1, 1), date(year, 7, 1), date(year, 12, 25), date(year, 12, 26)]
    days = monday_holidays(year) | set(fixed)
    for day in (d for d in fixed if d.weekday() >= 5):
        observed = day
        while observed.weekday() >= 5 or observed in days:
            observed += timedelta(days=1)
        days.add(observed)
    return days


SIGNALIZED = f"s.signal_system IS NOT NULL AND {FULL_TRAFFIC_SIGNAL}"
"""``is_signalized`` (D6 on #13): the intersection has a full traffic signal on a
signal system. False, not null, where there's no signal."""


def examples(
    data_dir: Path,
    out_dir: Path,
    split_file: Path | None = None,
    continuations: Path | None = None,
    layout_history: Path | None = None,
    school_calendar: Path | None = None,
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
    restrictions. Raises BuildError if a table is missing.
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
    history_sources = (
        f", (SELECT any_value(provenance) FROM read_parquet("
        f"{sql_string(first_seen)}))"
        if first_seen.is_file()
        else ""
    )
    with connect() as con:
        restriction_tables(con, data_dir / "staged", events)
        ends = segment_ends(con, t["segments"])
        # Looked up at call time so tests can point the default at a fixture.
        known = load_continuations(continuations or CONTINUATIONS_FILE)
        network = through_routes(ends, known)  # noqa: F841 (read by DuckDB)
        lanes = approach_lanes(con, t, RUSH_HOUR_FILE)  # noqa: F841
        ramps = expressway_access(con, t["segments"], ends)  # noqa: F841
        [(first, last)] = con.execute(
            f"SELECT year(min(count_date)), year(max(count_date)) FROM {t['hourly']}"
        ).fetchall()
        years = range(first or 1, (last or 0) + 1)
        holidays = sorted(day for year in years for day in ontario_holidays(year))
        # Schools also close on Easter Monday; New Year's, Christmas and Boxing
        # Day fall in the winter break, and observed days don't close them
        # (TDSB resumed on 2011-01-03).
        closed = [
            day
            for year in years
            for day in monday_holidays(year) | {easter(year) + timedelta(days=1)}
        ]
        for name, days in [("holidays", holidays), ("school_closed", closed)]:
            con.execute(
                f"CREATE TEMP TABLE {name} AS SELECT unnest($1::DATE[]) AS day", [days]
            )
        # Spells when schools were closed to in-person classes.
        con.execute(f"""
            INSERT INTO school_closed
            SELECT unnest(generate_series(first_day, last_day, INTERVAL 1 DAY))::DATE
            FROM read_csv({sql_string(SCHOOL_CLOSURES_FILE)}, header = true)
            """)
        calendar = sql_string(school_calendar or SCHOOL_CALENDAR_FILE)
        one_way = one_way_legs(ends)  # noqa: F841
        counted = {
            row[0]
            for row in con.execute(
                f"""SELECT DISTINCT centreline_intersection_id
                FROM {t["hourly"]} WHERE centreline_intersection_id IS NOT NULL"""
            ).fetchall()
        }
        speeds = segment_speeds(con, t)
        graph = TurnGraph(
            ends,
            pair_ends(ends, known)[0],
            dict(zip(speeds.segment, speeds.speed_kmh, strict=True)),
        )
        bans = con.sql(
            """SELECT DISTINCT centreline_intersection_id, approach, movement,
                known_from FROM restricted_movements WHERE rule IS NULL"""
        ).df()
        turns = turn_graph_features(  # noqa: F841
            graph, ends, bans, counted, date(last or 1, 12, 31)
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
        has_history = (
            "k.centreline_intersection_id NOT IN "
            f"({', '.join(map(str, never_counted))})"
            if never_counted
            else str(split is not None)
        )
        candidates = street_neighbours(ends, counted, allowed)  # noqa: F841
        signalled = {
            row[0]
            for row in con.execute(
                f"""SELECT DISTINCT centreline_intersection_id FROM {t["signals"]}
                WHERE centreline_intersection_id IS NOT NULL"""
            ).fetchall()
        }
        signal_candidates = street_neighbours(ends, counted, signalled)  # noqa: F841
        # The area trend never reads validation intersections (issue #33).
        trend_allowed = allowed - set(split.validation_ids) if split else set()
        nearby = road_neighbours(ends, counted, trend_allowed)  # noqa: F841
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
        sources_sql = f"""
            SELECT list_distinct(list_concat(
                (SELECT any_value(provenance) FROM {t["segments"]}),
                (SELECT any_value(provenance) FROM {t["signals"]}),
                (SELECT any_value(provenance) FROM {t["stations"]}),
                (SELECT any_value(provenance) FROM {t["segment_ways"]}),
                (SELECT any_value(provenance) FROM {t["osm_restrictions"]})
                {history_sources}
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
                legs AS (
                    SELECT unnest([from_intersection_id, to_intersection_id])
                            AS centreline_intersection_id,
                        road_class, road_class_code
                    FROM {t["segments"]}
                    WHERE {ROAD_CLASS_CODES}
                ),
                -- Roads ranked by Centreline code (lower is bigger: Expressway
                -- 201100, Major Arterial 201200, ..., Local 201500). The biggest
                -- and smallest road meeting there, plus how many legs, describe
                -- an intersection in three columns whatever its leg count.
                by_intersection AS (
                    SELECT centreline_intersection_id,
                        arg_min(road_class, road_class_code) AS highest_road_class,
                        arg_max(road_class, road_class_code) AS lowest_road_class,
                        min(road_class_code) AS highest_road_class_code,
                        CAST(count(*) AS INTEGER) AS leg_count
                    FROM legs
                    GROUP BY centreline_intersection_id
                ),
                -- Every count at the intersection, kept as an example or not:
                -- the City counted there either way.
                count_dates AS (
                    SELECT DISTINCT centreline_intersection_id, count_date
                    FROM {t["hourly"]}
                    WHERE centreline_intersection_id IS NOT NULL
                ),
                previous AS (
                    SELECT a.centreline_intersection_id, a.count_date,
                        max(b.count_date) AS previous_count_date
                    FROM count_dates AS a
                    JOIN count_dates AS b
                        ON b.centreline_intersection_id = a.centreline_intersection_id
                        AND b.count_date < a.count_date
                    GROUP BY ALL
                ),
                -- Departures from each count's hours by exit side: what a
                -- neighbour sends back along the street towards an example.
                flow AS (
                    SELECT centreline_intersection_id AS neighbour_id, count_date,
                        hour(hour_start) AS hour, {EXIT_SIDE} AS exit_side,
                        sum(volume) AS volume
                    FROM {t["hourly"]}
                    WHERE is_full_hour AND centreline_intersection_id IS NOT NULL
                    GROUP BY ALL
                ),
                -- The nearest neighbour up the approach's street with a count of
                -- the same hour dated before the example; its latest such count.
                -- Selection's (neighbour) skips validation intersections.
                {neighbour_cte("neighbour", f"c.neighbour_id NOT IN ({validation})"
                    if validation else "true")},
                {neighbour_cte("refit_neighbour", "true")},
                -- The same movement and hour at this intersection on its latest
                -- earlier count in the same Layout Period, not during
                -- construction; none at the split's location test intersections.
                last AS (
                    SELECT k.*, f.volume AS last_volume,
                        f.count_date AS last_volume_count_date,
                        date_diff('day', f.count_date, k.count_date) / 365.25
                            AS years_since_last_volume
                    FROM (SELECT DISTINCT centreline_intersection_id, count_date,
                            hour_start::TIME AS clock, approach, movement,
                            layout_period
                        FROM usable) AS k
                    JOIN {t["hourly"]} AS f
                        ON f.centreline_intersection_id = k.centreline_intersection_id
                        AND f.hour_start::TIME = k.clock
                        AND f.approach = k.approach AND f.movement = k.movement
                        AND f.is_full_hour AND f.count_date < k.count_date
                        AND f.layout_period IS NOT DISTINCT FROM k.layout_period
                        AND NOT coalesce(f.during_construction, false)
                    WHERE {has_history}
                    QUALIFY row_number() OVER (
                        PARTITION BY k.centreline_intersection_id, k.count_date,
                            k.clock, k.approach, k.movement
                        ORDER BY f.count_date DESC, f.count_id DESC) = 1
                ),
                -- Issue #33. Each count's cells (hour, approach, movement), and
                -- for each pair of counts at one intersection the later's
                -- volume over the earlier's in the cells both counted.
                cells AS (
                    SELECT centreline_intersection_id AS id, count_date,
                        hour_start::TIME AS clock, approach, movement,
                        avg(volume) AS volume
                    FROM {t["hourly"]}
                    WHERE is_full_hour AND NOT coalesce(during_construction, false)
                        AND centreline_intersection_id IN
                            (SELECT neighbour_id FROM nearby)
                    GROUP BY ALL
                ),
                change AS (
                    SELECT e.id, e.count_date AS earlier_date,
                        l.count_date AS later_date,
                        sum(l.volume) / sum(e.volume) AS ratio
                    FROM cells AS e JOIN cells AS l
                        ON l.id = e.id AND l.count_date > e.count_date
                        AND l.clock = e.clock AND l.approach = e.approach
                        AND l.movement = e.movement
                    GROUP BY ALL HAVING sum(e.volume) > 0
                ),
                -- Each neighbour's latest count dated before the example.
                latest AS (
                    SELECT k.centreline_intersection_id, k.count_date,
                        n.neighbour_id, max(d.count_date) AS later_date
                    FROM (SELECT DISTINCT centreline_intersection_id, count_date
                        FROM usable) AS k
                    JOIN nearby AS n
                        ON n.centreline_intersection_id = k.centreline_intersection_id
                    JOIN (SELECT DISTINCT id, count_date FROM cells) AS d
                        ON d.id = n.neighbour_id AND d.count_date < k.count_date
                    GROUP BY ALL
                ),
                -- Its change since its count nearest this intersection's last
                -- count, within a year of it.
                since_last AS (
                    SELECT k.*, c.ratio
                    FROM latest AS k
                    JOIN previous AS p
                        ON p.centreline_intersection_id = k.centreline_intersection_id
                        AND p.count_date = k.count_date
                    JOIN change AS c
                        ON c.id = k.neighbour_id AND c.later_date = k.later_date
                        AND abs(date_diff('day', c.earlier_date,
                            p.previous_count_date)) <= 365
                    WHERE {has_history}
                    QUALIFY row_number() OVER (
                        PARTITION BY k.centreline_intersection_id, k.count_date,
                            k.neighbour_id
                        ORDER BY abs(date_diff('day', c.earlier_date,
                            p.previous_count_date)), c.earlier_date) = 1
                ),
                -- History-free, so never-counted intersections have it too:
                -- the neighbour's change since its count before that one.
                recent AS (
                    SELECT k.*, c.ratio
                    FROM latest AS k
                    JOIN change AS c
                        ON c.id = k.neighbour_id AND c.later_date = k.later_date
                    QUALIFY row_number() OVER (
                        PARTITION BY k.centreline_intersection_id, k.count_date,
                            k.neighbour_id
                        ORDER BY c.earlier_date DESC) = 1
                ),
                recent_trend AS (
                    SELECT centreline_intersection_id, count_date,
                        median(ratio) AS recent_area_trend,
                        max(later_date) AS recent_area_trend_source_date,
                        list(neighbour_id ORDER BY neighbour_id)
                            AS recent_area_trend_neighbour_ids
                    FROM recent GROUP BY ALL HAVING count(*) >= 3
                ),
                trend AS (
                    SELECT centreline_intersection_id, count_date,
                        median(ratio) AS area_trend,
                        max(later_date) AS area_trend_source_date,
                        list(neighbour_id ORDER BY neighbour_id)
                            AS area_trend_neighbour_ids
                    FROM since_last GROUP BY ALL HAVING count(*) >= 3
                ),
                transit AS (
                    SELECT k.centreline_intersection_id, k.count_date,
                        min(ST_Distance({projected("i.location")},
                            {projected("ST_Point(s.longitude, s.latitude)")})) / 1000
                            AS rapid_transit_km
                    FROM (SELECT DISTINCT centreline_intersection_id, count_date
                        FROM usable) AS k
                    JOIN {t["intersections"]} AS i
                        ON i.centreline_intersection_id = k.centreline_intersection_id
                    JOIN {t["stations"]} AS s
                        ON coalesce(s.opened <= k.count_date, true)
                        AND coalesce(s.closed > k.count_date, true)
                    GROUP BY ALL
                ),
                {TURN_BANNED},
                {RIGHT_ON_RED},
                defaults AS (
                    SELECT * FROM read_csv({sql_string(LANE_DEFAULTS_FILE)},
                        columns = {{'road_class': 'VARCHAR',
                            'lanes_per_direction': 'INTEGER',
                            'curb_parking': 'BOOLEAN', 'source': 'VARCHAR'}})
                ),
                -- The nearest signal up the approach's street, among signals
                -- activated before the count date.
                next_signal AS (
                    SELECT k.centreline_intersection_id, k.count_date, k.approach,
                        min(c.distance_km) AS next_signal_km,
                        arg_min(s.activation_date, c.distance_km)
                            AS next_signal_activated
                    FROM (SELECT DISTINCT centreline_intersection_id, count_date,
                            approach FROM usable) AS k
                    JOIN signal_candidates AS c
                        ON c.centreline_intersection_id = k.centreline_intersection_id
                        AND c.side = k.approach
                    JOIN {t["signals"]} AS s
                        ON s.centreline_intersection_id = c.neighbour_id
                        AND s.activation_date < k.count_date
                    GROUP BY ALL
                ),
                -- A school year runs from September 1 to August 31; dates
                -- outside every school year on file stay unknown.
                school AS (
                    SELECT d.count_date,
                        isodow(d.count_date) <= 5
                        AND d.count_date BETWEEN c.first_day AND c.last_day
                        AND d.count_date NOT BETWEEN c.winter_break_start
                            AND c.winter_break_end
                        AND d.count_date NOT BETWEEN c.march_break_start
                            AND c.march_break_end
                        AND d.count_date NOT IN (SELECT day FROM school_closed)
                            AS is_school_day
                    FROM (SELECT DISTINCT count_date FROM usable) AS d
                    JOIN read_csv({calendar}, header = true) AS c
                        ON d.count_date BETWEEN make_date(year(c.first_day), 9, 1)
                            AND make_date(year(c.last_day), 8, 31)
                ),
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
                    l.last_volume_count_date,
                    g.area_trend_source_date, g.area_trend_neighbour_ids,
                    rg.recent_area_trend_source_date,
                    rg.recent_area_trend_neighbour_ids,
                    net.through_route_km, net.crossing_route_km, net.betweenness,
                    ln.approach_lanes, ln.through_lanes, ln.left_turn_lanes,
                    ln.right_turn_lanes,
                    -- Parking takes a lane where allowed, except in no-stopping
                    -- hours on weekdays other than public holidays; a lane is
                    -- always left.
                    CASE WHEN coalesce(ln.approach_lanes, d.lanes_per_direction) = 0
                        THEN 0
                        ELSE greatest(1,
                            coalesce(ln.approach_lanes, d.lanes_per_direction)
                            - CASE WHEN coalesce(ln.curb_parking, d.curb_parking)
                                AND NOT (isodow(h.count_date) <= 5
                                    AND h.count_date NOT IN (SELECT day FROM holidays)
                                    AND (coalesce(ln.no_stopping_hours, 0)
                                        >> hour(h.hour_start)) & 1 = 1)
                                THEN 1 ELSE 0 END)
                        END AS effective_lanes,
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
                LEFT JOIN last AS l
                    ON l.centreline_intersection_id = h.centreline_intersection_id
                    AND l.count_date = h.count_date
                    AND l.clock = h.hour_start::TIME
                    AND l.approach = h.approach AND l.movement = h.movement
                LEFT JOIN transit AS tr
                    ON tr.centreline_intersection_id = h.centreline_intersection_id
                    AND tr.count_date = h.count_date
                LEFT JOIN school AS sc ON sc.count_date = h.count_date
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
                -- The graph of the restrictions known before the count date.
                LEFT JOIN turns AS tg
                    ON tg.centreline_intersection_id = h.centreline_intersection_id
                    AND tg.approach = h.approach AND tg.movement = h.movement
                    AND h.count_date > tg.after AND h.count_date <= tg.until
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
