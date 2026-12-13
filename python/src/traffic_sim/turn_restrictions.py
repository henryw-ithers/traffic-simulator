"""Turn restrictions for the Volume Model's examples (issue #30, group 2 of #25).

``restriction_tables`` turns today's OpenStreetMap turn-restriction relations
(``staged/osm_turn_restrictions``) into three temp tables:

- ``restricted_movements``: per relation joined to a Centreline intersection,
  the TMC approach it starts from and each movement it bans, with its rule
  (null for an all-day ban), ``known_from``, the date from which it is known,
  and ``via_slip_lane``, whether its ``from`` or ``to`` way is a slip lane or
  ramp (``highway`` ``*_link``, ``service`` or ``motorway``), and
  ``at_divided_road``, a heuristic for a divided road (see ``DIVIDED_ROAD_M``);
- ``on_red_movements``: the same for "no right turn on red" rules
  (``restriction=no_right_turn_on_red`` or ``restriction:on_red=no_right_turn``),
  whose movement is the right turn;
- ``restriction_hours``: per rule, the month, ISO day of week and hour it
  covers. ``applies`` is null where the rule couldn't be read.

The approach is the compass side of the intersection the ``from`` way leaves
the via node on (its bearing over the first ``LOOK_AHEAD_M``). The movements come
from the restriction's type: ``no_left_turn`` bans the left turn, and
``only_right_turn`` bans the left turn and straight on. U-turns aren't TMC
movements, so they're left out. An on-red rule doesn't ban the right turn, so
it goes in its own table and flag, ``right_on_red_banned``.

A relation's dates: today's rule was mapped no later than ``tags_since`` in
``staged/osm_first_seen``, the January 1 snapshot from which its restriction
tags have been as they are today (ADR-0016 amendment 2), or the extract's own
date when no snapshots are staged. A rule already in the 2014 snapshot dates
from 2014-01-01: "before 2014". If the intersection's layout
history has a layout change on or before that date, the latest such change is
taken as when the rule came in. ``known_from`` is that date.

A peak-hour ban covers a count hour if it covers any part of it.
"""

from __future__ import annotations

import re
from pathlib import Path

import duckdb
import pandas as pd

from traffic_sim.compass import side_sql
from traffic_sim.layout_history import LayoutEvent
from traffic_sim.marts import load_layout_events, projected
from traffic_sim.network_features import LOOK_AHEAD_M
from traffic_sim.staging import sql_string

BANNED = {
    "no_left_turn": ("left",),
    "no_right_turn": ("right",),
    "no_straight_on": ("through",),
    "only_left_turn": ("through", "right"),
    "only_right_turn": ("left", "through"),
    "only_straight_on": ("left", "right"),
}
"""The TMC movements each OpenStreetMap restriction type bans."""

ON_RED = {"no_right_turn": ("right",)}
"""The movement an on-red rule covers, by its ``restriction:on_red`` value."""

ON_RED_VALUE = """coalesce(tags['restriction:on_red'],
    tags['restriction:on_red:conditional'],
    CASE WHEN starts_with(coalesce(restriction, tags['restriction:conditional']),
        'no_right_turn_on_red')
    THEN replace(coalesce(restriction, tags['restriction:conditional']),
        'no_right_turn_on_red', 'no_right_turn') END)"""
"""A relation's on-red rule, spelled as ``restriction:on_red`` would have it."""

PLAIN_VALUE = "coalesce(restriction, tags['restriction:conditional'])"
"""A relation's restriction. A plain one is all day, whatever a conditional
one adds."""

VIA_END_M = 1.0
"""How near an end of the ``from`` way the via node must be. A way running
through the via has two directions, so its approach is unknown."""

DIVIDED_ROAD_M = 40.0
"""A relation is at a divided road if its ``from`` and ``to`` ways have the same
name, or a one-way of either has a same-named one-way, not a slip lane, within
this distance of the via node but more than ``SAME_WAY_M`` from it (a second
carriageway), or its Centreline intersection has relations at more than one
via node."""
# shortcut: 40 m is a geometric guess never checked on the ground; check it
# against signs or the City's road data if the divided-road flag matters.

SAME_WAY_M = 3.0
"""A way this near the via node passes through it, so isn't a second
carriageway."""

DAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
RULE = re.compile(
    r"^(?:(?P<months>[A-Z][a-z]{2}(?:-[A-Z][a-z]{2})?):\s*)?"
    r"(?P<days>(?:Mo|Tu|We|Th|Fr|Sa|Su|Sun)(?:-(?:Mo|Tu|We|Th|Fr|Sa|Su|Sun))?"
    r"(?:,(?:Mo|Tu|We|Th|Fr|Sa|Su)(?:-(?:Mo|Tu|We|Th|Fr|Sa|Su))?)*)?\s*"
    r"(?P<times>\d{1,2}:\d{2}-\d{1,2}:\d{2}(?:\s*,\s*\d{1,2}:\d{2}-\d{1,2}:\d{2})*)?$"
)


def _span(names: list[str], text: str) -> set[int]:
    """1-based positions covered by ``Mo-Fr``, ``Sep-Jun`` or ``Sa``; wraps round."""
    first, _, last = (
        name[:2] if names is DAYS else name for name in text.partition("-")
    )
    a = names.index(first)
    b = names.index(last) if last else a
    return {(a + i) % len(names) + 1 for i in range((b - a) % len(names) + 1)}


def _minutes(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def rule_cover(rule: str) -> set[tuple[int, int, int]] | None:
    """The (month, ISO day, hour) a rule like ``Mo-Fr 07:00-09:00,16:00-18:00``
    covers, or None if it can't be read. Rules may be split by ``;``."""
    covered: set[tuple[int, int, int]] = set()
    for part in rule.strip().strip("()").split(";"):
        match = RULE.match(part.strip())
        if not match or not part.strip():
            return None
        months = (
            _span(MONTHS, match["months"]) if match["months"] else set(range(1, 13))
        )
        days = (
            set().union(*(_span(DAYS, d) for d in match["days"].split(",")))
            if match["days"]
            else set(range(1, 8))
        )
        minutes: set[int] = set()
        for window in (match["times"] or "00:00-24:00").split(","):
            start, end = (_minutes(c) for c in window.strip().split("-"))
            length = (end - start) % 1440 or 1440
            minutes |= {(start + m) % 1440 for m in range(length)}
        hours = {m // 60 for m in minutes}
        covered |= {(mo, d, h) for mo in months for d in days for h in hours}
    return covered


def restriction_hours(rules: list[str]) -> pd.DataFrame:
    """One row per rule, month, ISO day and hour: whether the rule covers it
    (null for a rule that can't be read)."""
    rows = []
    for rule in rules:
        cover = rule_cover(rule)
        rows += [
            (rule, mo, d, h, None if cover is None else (mo, d, h) in cover)
            for mo in range(1, 13)
            for d in range(1, 8)
            for h in range(24)
        ]
    return pd.DataFrame(
        rows, columns=["rule", "month", "day_of_week", "hour", "applies"]
    ).astype({"applies": "boolean"})


def restriction_tables(
    con: duckdb.DuckDBPyConnection, staged_dir: Path, events: list[LayoutEvent]
) -> None:
    """Create the ``restricted_movements``, ``on_red_movements`` and
    ``restriction_hours`` temp tables."""
    load_layout_events(con, staged_dir, events)
    first_seen = staged_dir / "osm_first_seen.parquet"
    history = (
        f"""SELECT osm_id, tags_since FROM read_parquet({sql_string(first_seen)})
            WHERE history = 'turn_restrictions' AND osm_type = 'relation'"""
        if first_seen.is_file()
        else "SELECT NULL::BIGINT AS osm_id, NULL::DATE AS tags_since"
    )
    for table in ("restricted_movements", "on_red_movements"):
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE {table} (osm_relation_id BIGINT,
                centreline_intersection_id BIGINT, approach VARCHAR,
                movement VARCHAR, rule VARCHAR, known_from DATE,
                via_slip_lane BOOLEAN, at_divided_road BOOLEAN)
            """)
    restrictions = staged_dir / "osm_turn_restrictions.parquet"
    [(found,)] = con.execute(
        f"SELECT count(*) FROM read_parquet({sql_string(restrictions)})"
    ).fetchall()
    # An empty table's geometry reads back untyped, so there's nothing to locate.
    if found:
        locate_restrictions(
            con, staged_dir, history, BANNED, PLAIN_VALUE, "restricted_movements"
        )
        locate_restrictions(
            con, staged_dir, history, ON_RED, ON_RED_VALUE, "on_red_movements"
        )
    rules = [rule for (rule,) in con.execute("""SELECT rule FROM restricted_movements
            UNION SELECT rule FROM on_red_movements""").fetchall() if rule is not None]
    hours = restriction_hours(rules)  # noqa: F841 (read by DuckDB)
    con.execute("""CREATE OR REPLACE TEMP TABLE restriction_hours AS
        SELECT rule::VARCHAR AS rule, month::INTEGER AS month,
            day_of_week::INTEGER AS day_of_week, hour::INTEGER AS hour,
            applies::BOOLEAN AS applies
        FROM hours""")


def locate_restrictions(
    con: duckdb.DuckDBPyConnection,
    staged_dir: Path,
    history: str,
    kinds: dict[str, tuple[str, ...]],
    value: str,
    table: str,
) -> None:
    """Insert into ``table`` the movements each relation's ``value`` (a SQL
    expression, ``kind @ rule``) covers by ``kinds``."""
    ways = f"read_parquet({sql_string(staged_dir / 'osm_ways.parquet')})"
    restrictions = staged_dir / "osm_turn_restrictions.parquet"
    covered = ", ".join(
        f"{sql_string(kind)}: {list(movements)}" for kind, movements in kinds.items()
    )
    con.execute(f"""
        INSERT INTO {table}
        WITH r AS (
            SELECT osm_relation_id, centreline_intersection_id, from_way_id,
                to_way_id, via_location, osm_timestamp, {value} AS value
            FROM read_parquet({sql_string(restrictions)})
            WHERE centreline_intersection_id IS NOT NULL
        ),
        typed AS (
            SELECT *, trim(split_part(value, '@', 1)) AS kind,
                nullif(trim(split_part(value, '@', 2)), '') AS rule
            FROM r
        ),
        located AS (
            SELECT t.*, {projected("w.geometry")} AS line,
                {projected("t.via_location")} AS via,
                coalesce(list_bool_or([hw LIKE '%\\_link' ESCAPE '\\'
                    OR hw IN ('service', 'motorway') FOR hw IN [w.highway,
                    tw.highway]]), false) AS via_slip_lane,
                w.name AS from_name, w.tags['oneway'] AS from_oneway,
                tw.name AS to_name, tw.tags['oneway'] AS to_oneway
            FROM typed AS t
            JOIN {ways} AS w ON w.osm_way_id = t.from_way_id
            LEFT JOIN {ways} AS tw ON tw.osm_way_id = t.to_way_id
            WHERE t.kind IN ({", ".join(sql_string(k) for k in kinds)})
        ),
        -- A same-named one-way carriageway near the via node, not through it.
        second_carriageway AS (
            SELECT DISTINCT l.osm_relation_id
            FROM located AS l
            JOIN {ways} AS o
                ON ((o.name = l.from_name AND l.from_oneway = 'yes')
                    OR (o.name = l.to_name AND l.to_oneway = 'yes'))
                AND o.tags['oneway'] = 'yes'
                AND o.osm_way_id NOT IN (l.from_way_id, l.to_way_id)
                AND o.highway NOT LIKE '%\\_link' ESCAPE '\\'
                AND ST_DWithin({projected("o.geometry")}, l.via, {DIVIDED_ROAD_M})
                AND ST_Distance({projected("o.geometry")}, l.via) > {SAME_WAY_M}
        ),
        several_vias AS (
            SELECT centreline_intersection_id
            FROM read_parquet({sql_string(restrictions)})
            WHERE centreline_intersection_id IS NOT NULL
            GROUP BY 1 HAVING count(DISTINCT via_node_id) > 1
        ),
        measured AS (
            SELECT *, ST_Length(line) AS length_m,
                ST_LineLocatePoint(line, via) AS f
            FROM located
        ),
        bearing AS (
            SELECT *, degrees(ST_Azimuth(via, ST_LineInterpolatePoint(line,
                CASE WHEN f * length_m <= {VIA_END_M}
                    THEN least(1, {LOOK_AHEAD_M} / length_m)
                    ELSE greatest(0, 1 - {LOOK_AHEAD_M} / length_m) END)))
                AS from_bearing
            FROM measured
            WHERE length_m > 0 AND (f * length_m <= {VIA_END_M}
                OR (1 - f) * length_m <= {VIA_END_M})
        ),
        dated AS (
            SELECT b.*, CAST(coalesce(h.tags_since, b.osm_timestamp) AS DATE)
                AS mapped_by,
                coalesce(b.from_name = b.to_name, false)
                OR b.osm_relation_id IN (SELECT * FROM second_carriageway)
                OR b.centreline_intersection_id IN (SELECT * FROM several_vias)
                AS at_divided_road
            FROM bearing AS b
            LEFT JOIN ({history}) AS h ON h.osm_id = b.osm_relation_id
        )
        SELECT d.osm_relation_id, d.centreline_intersection_id,
            {side_sql('d.from_bearing')} AS approach,
            unnest(MAP {{{covered}}}[d.kind]) AS movement,
            d.rule,
            coalesce(max(e.start_date), d.mapped_by) AS known_from,
            d.via_slip_lane, d.at_divided_road
        FROM dated AS d
        LEFT JOIN layout_events AS e
            ON e.centreline_intersection_id = d.centreline_intersection_id
            AND e.kind = 'layout_change' AND e.start_date <= d.mapped_by
        GROUP BY d.osm_relation_id, d.centreline_intersection_id, d.from_bearing,
            d.kind, d.rule, d.mapped_by, d.via_slip_lane, d.at_divided_road
        """)


def flag_ctes(name: str, table: str, flag: str, source: str) -> str:
    """CTEs ``name`` and ``name_dated`` giving ``flag`` per example row from
    ``table``, with the deciding relation as ``source_id`` and its
    ``source_known_from``, ``source_via_slip_lane`` and
    ``source_at_divided_road``."""
    return f"""
    -- Per example row: true if a rule in {table} known before the count
    -- covers its hour; unknown (null) if one isn't yet known, or its rule can't
    -- be read; otherwise false. The deciding relation and its date are kept
    -- for the leak audit.
    {name} AS (
        SELECT k.centreline_intersection_id, k.count_date, k.hour_start,
            k.approach, k.movement,
            CASE WHEN bool_or(m.known_from < k.count_date
                    AND coalesce(rh.applies, m.rule IS NULL)) THEN true
                WHEN bool_or(NOT m.known_from < k.count_date
                    OR (m.rule IS NOT NULL AND rh.applies IS NULL)) THEN NULL
                ELSE false END AS {flag},
            -- Ties go to the earliest known relation, then the lowest id, so
            -- every build credits the same one.
            arg_max(m.osm_relation_id, (CASE
                WHEN m.known_from < k.count_date
                    AND coalesce(rh.applies, m.rule IS NULL) THEN 2
                WHEN NOT m.known_from < k.count_date
                    OR (m.rule IS NOT NULL AND rh.applies IS NULL) THEN 1
                ELSE 0 END, -epoch(m.known_from), -m.osm_relation_id))
                AS {source}_id
        FROM (SELECT DISTINCT centreline_intersection_id, count_date, hour_start,
                approach, movement FROM usable) AS k
        JOIN {table} AS m
            ON m.centreline_intersection_id = k.centreline_intersection_id
            AND m.approach = k.approach AND m.movement = k.movement
        LEFT JOIN restriction_hours AS rh
            ON rh.rule = m.rule AND rh.month = month(k.count_date)
            AND rh.day_of_week = isodow(k.count_date)
            AND rh.hour = hour(k.hour_start)
        GROUP BY ALL
    ),
    {name}_dated AS (
        SELECT t.*, m.known_from AS {source}_known_from,
            m.via_slip_lane AS {source}_via_slip_lane,
            m.at_divided_road AS {source}_at_divided_road
        FROM {name} AS t
        JOIN {table} AS m
            ON m.osm_relation_id = t.{source}_id
            AND m.centreline_intersection_id = t.centreline_intersection_id
            AND m.approach = t.approach AND m.movement = t.movement
    )"""


TURN_BANNED = flag_ctes(
    "turn", "restricted_movements", "turn_banned", "turn_restriction"
)
RIGHT_ON_RED = flag_ctes(
    "on_red", "on_red_movements", "right_on_red_banned", "right_on_red_restriction"
)
"""The examples' turn-restriction CTEs, over ``usable`` and the temp tables."""
