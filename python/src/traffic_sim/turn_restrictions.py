"""Turn restrictions for the Volume Model's examples (issue #30, group 2 of #25).

``restriction_tables`` turns today's OpenStreetMap turn-restriction relations
(``staged/osm_turn_restrictions``) into two temp tables:

- ``restricted_movements``: per relation joined to a Centreline intersection,
  the TMC approach it starts from and each movement it bans, with its rule
  (null for an all-day ban) and ``known_from``, the date from which it is known;
- ``restriction_hours``: per rule, the month, ISO day of week and hour it
  covers. ``applies`` is null where the rule couldn't be read.

The approach is the compass side of the intersection the ``from`` way leaves
the via node on (its bearing over the first ``LOOK_AHEAD_M``). The movements come
from the restriction's type: ``no_left_turn`` bans the left turn, and
``only_right_turn`` bans the left turn and straight on. U-turns and
``no_right_turn_on_red`` aren't TMC movements, so they're left out.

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

VIA_END_M = 1.0
"""How near an end of the ``from`` way the via node must be. A way running
through the via has two directions, so its approach is unknown."""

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
    """Create the ``restricted_movements`` and ``restriction_hours`` temp tables."""
    load_layout_events(con, staged_dir, events)
    first_seen = staged_dir / "osm_first_seen.parquet"
    history = (
        f"""SELECT osm_id, tags_since FROM read_parquet({sql_string(first_seen)})
            WHERE history = 'turn_restrictions' AND osm_type = 'relation'"""
        if first_seen.is_file()
        else "SELECT NULL::BIGINT AS osm_id, NULL::DATE AS tags_since"
    )
    banned = ", ".join(
        f"{sql_string(kind)}: {list(movements)}" for kind, movements in BANNED.items()
    )
    con.execute("""
        CREATE OR REPLACE TEMP TABLE restricted_movements (osm_relation_id BIGINT,
            centreline_intersection_id BIGINT, approach VARCHAR, movement VARCHAR,
            rule VARCHAR, known_from DATE)
        """)
    restrictions = staged_dir / "osm_turn_restrictions.parquet"
    [(found,)] = con.execute(
        f"SELECT count(*) FROM read_parquet({sql_string(restrictions)})"
    ).fetchall()
    # An empty table's geometry reads back untyped, so there's nothing to locate.
    if found:
        locate_restrictions(con, staged_dir, history, banned)
    rules = [
        rule
        for (rule,) in con.execute(
            "SELECT DISTINCT rule FROM restricted_movements WHERE rule IS NOT NULL"
        ).fetchall()
    ]
    hours = restriction_hours(rules)  # noqa: F841 (read by DuckDB)
    con.execute("""CREATE OR REPLACE TEMP TABLE restriction_hours AS
        SELECT rule::VARCHAR AS rule, month::INTEGER AS month,
            day_of_week::INTEGER AS day_of_week, hour::INTEGER AS hour,
            applies::BOOLEAN AS applies
        FROM hours""")


def locate_restrictions(
    con: duckdb.DuckDBPyConnection, staged_dir: Path, history: str, banned: str
) -> None:
    con.execute(f"""
        INSERT INTO restricted_movements
        WITH r AS (
            -- A plain restriction is all day, whatever a conditional one adds.
            SELECT osm_relation_id, centreline_intersection_id, from_way_id,
                via_location, osm_timestamp,
                coalesce(restriction, tags['restriction:conditional']) AS value
            FROM read_parquet(
                {sql_string(staged_dir / "osm_turn_restrictions.parquet")})
            WHERE centreline_intersection_id IS NOT NULL
        ),
        typed AS (
            SELECT *, trim(split_part(value, '@', 1)) AS kind,
                nullif(trim(split_part(value, '@', 2)), '') AS rule
            FROM r
        ),
        located AS (
            SELECT t.*, {projected("w.geometry")} AS line,
                {projected("t.via_location")} AS via
            FROM typed AS t
            JOIN read_parquet({sql_string(staged_dir / "osm_ways.parquet")}) AS w
                ON w.osm_way_id = t.from_way_id
            WHERE t.kind IN ({", ".join(sql_string(k) for k in BANNED)})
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
                AS mapped_by
            FROM bearing AS b
            LEFT JOIN ({history}) AS h ON h.osm_id = b.osm_relation_id
        )
        SELECT d.osm_relation_id, d.centreline_intersection_id,
            'NESW'[CAST(round(d.from_bearing / 90) AS INTEGER) % 4 + 1] AS approach,
            unnest(MAP {{{banned}}}[d.kind]) AS movement,
            d.rule,
            coalesce(max(e.start_date), d.mapped_by) AS known_from
        FROM dated AS d
        LEFT JOIN layout_events AS e
            ON e.centreline_intersection_id = d.centreline_intersection_id
            AND e.kind = 'layout_change' AND e.start_date <= d.mapped_by
        GROUP BY d.osm_relation_id, d.centreline_intersection_id, d.from_bearing,
            d.kind, d.rule, d.mapped_by
        """)


TURN_BANNED = """
    -- Per example row: banned (true) if a restriction known before the count
    -- covers its hour; unknown (null) if one isn't yet known, or its rule can't
    -- be read; otherwise allowed (false). The deciding relation and its date
    -- are kept for the leak audit.
    turn AS (
        SELECT k.centreline_intersection_id, k.count_date, k.hour_start,
            k.approach, k.movement,
            CASE WHEN bool_or(m.known_from < k.count_date
                    AND coalesce(rh.applies, m.rule IS NULL)) THEN true
                WHEN bool_or(NOT m.known_from < k.count_date
                    OR (m.rule IS NOT NULL AND rh.applies IS NULL)) THEN NULL
                ELSE false END AS turn_banned,
            arg_max(m.osm_relation_id, CASE
                WHEN m.known_from < k.count_date
                    AND coalesce(rh.applies, m.rule IS NULL) THEN 2
                WHEN NOT m.known_from < k.count_date
                    OR (m.rule IS NOT NULL AND rh.applies IS NULL) THEN 1
                ELSE 0 END) AS turn_restriction_id
        FROM (SELECT DISTINCT centreline_intersection_id, count_date, hour_start,
                approach, movement FROM usable) AS k
        JOIN restricted_movements AS m
            ON m.centreline_intersection_id = k.centreline_intersection_id
            AND m.approach = k.approach AND m.movement = k.movement
        LEFT JOIN restriction_hours AS rh
            ON rh.rule = m.rule AND rh.month = month(k.count_date)
            AND rh.day_of_week = isodow(k.count_date)
            AND rh.hour = hour(k.hour_start)
        GROUP BY ALL
    ),
    turn_dated AS (
        SELECT t.*, m.known_from AS turn_restriction_known_from
        FROM turn AS t
        JOIN restricted_movements AS m
            ON m.osm_relation_id = t.turn_restriction_id
            AND m.centreline_intersection_id = t.centreline_intersection_id
            AND m.approach = t.approach AND m.movement = t.movement
    )"""
"""The examples' turn-restriction CTEs, over ``usable`` and the temp tables."""
