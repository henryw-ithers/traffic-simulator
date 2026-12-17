"""Trip-generator features (issue #42, part 2b on #40), from Henry's list of
places that draw traffic (``reference/trip_generators.csv``: malls, hospitals,
schools, rapid-transit stations, university parking and the like, each with an
``impact_score`` of 0 to 10 against Yorkdale):

- ``trip_generator_impact_500m`` and ``trip_generator_impact_2km``: the total
  impact score of the places open on the count date within 500 m and 2 km;
- ``major_trip_generator_km``: the straight-line distance to the nearest place
  open on the count date that scores 5 or more.

A place counts only while open: a blank ``opened`` means open since before
1984 (the first count), a blank ``closed`` still open. A year-only or
year-and-month date counts only while the place was certainly open: it opens
on the first day after the year or month it names and closes on the first day
of it. Places with no score (event venues, stations without ridership) add
nothing. The Green P parking listed beside a place (``nearby_public_parking``)
is never added (Henry's decision in ``docs/drafts/trip-generators.md``).

``trip_generator_tables`` registers ``trip_generator_places``;
``trip_generator_cte`` gives the ``trip_generators`` CTE, one row per
intersection and count date in ``usable``.
"""

from __future__ import annotations

import csv
import re
from datetime import date, timedelta
from pathlib import Path

import duckdb

from traffic_sim.marts import projected
from traffic_sim.pipeline import REFERENCE_DIR
from traffic_sim.raw import BuildError

TRIP_GENERATORS_FILE = REFERENCE_DIR / "trip_generators.csv"
"""Henry's trip-generator list, each place scored 0 to 10 against Yorkdale."""

NEAR_M = 500
WIDE_M = 2000
MAJOR_SCORE = 5.0

_DATE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")


def _period(text: str, place: str) -> tuple[date, date] | None:
    """The first day of the year, month or day ``text`` names, and the first
    day after it; None if blank."""
    if not text:
        return None
    match = _DATE.match(text)
    if not match:
        raise BuildError(f"trip generator {place!r}: unreadable date {text!r}")
    year, month, day = (int(g) if g else None for g in match.groups())
    try:
        if day:
            first = date(year, month, day)
            return first, first + timedelta(days=1)
        if month:
            after = date(year + month // 12, month % 12 + 1, 1)
            return date(year, month, 1), after
    except ValueError as error:
        raise BuildError(f"trip generator {place!r}: {error}") from error
    return date(year, 1, 1), date(year + 1, 1, 1)


def load_places(
    path: Path,
) -> list[tuple[str, float, float, float, date | None, date | None]]:
    """The scored places in ``path``: name, score, longitude, latitude, the
    first day it counts (or None) and the first day it no longer counts (or
    None)."""
    places = []
    with Path(path).open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            name = row["name"]
            if not row["impact_score"].strip():
                continue
            opened = _period(row["opened"].strip(), name)
            closed = _period(row["closed"].strip(), name)
            try:
                score = float(row["impact_score"])
                lon, lat = float(row["longitude"]), float(row["latitude"])
            except ValueError as error:
                raise BuildError(f"trip generator {name!r}: {error}") from error
            places.append(
                (
                    name,
                    score,
                    lon,
                    lat,
                    opened[1] if opened else None,
                    closed[0] if closed else None,
                )
            )
    return places


def trip_generator_tables(con: duckdb.DuckDBPyConnection, path: Path) -> None:
    """Register ``trip_generator_places`` on ``con`` from the list at ``path``:
    ``score``, ``xy`` (projected point), ``counts_from`` and ``counts_until``
    (null for open-ended)."""
    con.execute("""
        CREATE OR REPLACE TEMP TABLE trip_generator_raw (
            name VARCHAR, score DOUBLE, longitude DOUBLE, latitude DOUBLE,
            counts_from DATE, counts_until DATE)
        """)
    places = load_places(path)
    if places:
        con.executemany(
            "INSERT INTO trip_generator_raw VALUES (?, ?, ?, ?, ?, ?)", places
        )
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE trip_generator_places AS
        SELECT name, score, counts_from, counts_until,
            {projected("ST_Point(longitude, latitude)")} AS xy
        FROM trip_generator_raw
        """)


def trip_generator_cte(intersections: str) -> str:
    """The ``trip_generators`` CTE over ``usable``, the ``intersections``
    relation and ``trip_generator_places``."""
    return f"""trip_generators AS (
                    SELECT k.centreline_intersection_id, k.count_date,
                        coalesce(sum(g.score) FILTER (
                            WHERE ST_Distance(k.xy, g.xy) <= {NEAR_M}), 0)
                            AS trip_generator_impact_500m,
                        coalesce(sum(g.score) FILTER (
                            WHERE ST_Distance(k.xy, g.xy) <= {WIDE_M}), 0)
                            AS trip_generator_impact_2km,
                        min(ST_Distance(k.xy, g.xy)) FILTER (
                            WHERE g.score >= {MAJOR_SCORE}) / 1000
                            AS major_trip_generator_km
                    FROM (
                        SELECT u.centreline_intersection_id, u.count_date,
                            {projected("any_value(i.location)")} AS xy
                        FROM usable AS u
                        JOIN {intersections} AS i
                            ON i.centreline_intersection_id
                                = u.centreline_intersection_id
                        GROUP BY ALL
                    ) AS k
                    LEFT JOIN trip_generator_places AS g
                        ON coalesce(g.counts_from <= k.count_date, true)
                        AND coalesce(g.counts_until > k.count_date, true)
                    GROUP BY k.centreline_intersection_id, k.count_date
                )"""
