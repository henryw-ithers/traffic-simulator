"""Bike lane features (issue #47, spec #40): ``bike_facility``, the type of
bikeway on the approach's leg in the count's year, from the City's Cycling
Network (``staged/cycling_network.parquet``).

A bikeway runs along a leg (the Centreline segment ``lanes.legs`` takes for
the approach's side) when the leg's quarter, half and three-quarter points
are all within ``MATCH_TOLERANCE_M`` of it and it runs along the leg
(``ALONG_SHARE``), so a bikeway crossing the leg, or on the cross street of a
short leg, doesn't match. Its type is its ``INFRA_HIGHORDER`` (the
better of the street's two sides; the data doesn't say which side is which),
mapped to ``FACILITY_TYPES`` by ``reference/bike_facility_types.csv``.

The network is today's, dated by year only. For a count in year Y, a bikeway
installed in year I and changed in year C (the later of ``UPGRADED`` and a
year in ``CONVERTED``) is:

- absent when Y < I; blank (unknown) when Y = I, and when I is 2001 and
  Y <= 2001, since the City labels every bikeway installed before 2001 as 2001;
- ``bike route, earlier type unknown`` when I < Y < C, blank when Y = C,
  and its type after C. An ``UPGRADED`` of 1, a change with no year, makes
  every year after I unknown. A ``CONVERTED`` of 1 or 0 is a flag beside an
  ``UPGRADED`` year (every such row has one), not a year.

A leg with several bikeways takes the most uncertain answer (blank, then
unknown), else the best type; with none it is ``none``. Removed bikeways
(Jarvis St's, 2012) aren't in the data, so they read as ``none``.
``bike_facility_known_from`` is the year the answer rests on: the deciding
bikeway's install year, or the year it changed if its type is today's (for the
leak audit, never a feature).

``bike_lane_tables`` registers ``bike_facilities``, one row per approach leg
and bikeway; ``bike_lanes_cte`` gives the ``bike_lanes`` CTE over it and
``usable``; ``bike_facility_sql`` gives the column's expression.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from traffic_sim.lanes import legs
from traffic_sim.marts import projected
from traffic_sim.pipeline import REFERENCE_DIR
from traffic_sim.raw import BuildError
from traffic_sim.staging import sql_string

BIKE_FACILITY_TYPES_FILE = REFERENCE_DIR / "bike_facility_types.csv"
"""The City's infrastructure values and their facility types, each sourced."""

CYCLING_NETWORK = "staged/cycling_network.parquet"

MATCH_TOLERANCE_M = 20.0
ALONG_SHARE = 0.5
"""A matched bikeway's nearest points to the leg's quarter and three-quarter
points are at least this share of those points' own distance apart."""

FACILITY_TYPES = {
    "shared": 1,
    "painted lane": 2,
    "buffered lane": 3,
    "multi-use path": 4,
    "cycle track": 5,
}
"""Facility types, ranked worst to best as the City ranks its infrastructure
(``INFRA_LOWORDER``'s data dictionary): shared space, then painted and
buffered lanes, multi-use trails and cycle tracks."""

UNKNOWN_EARLIER = "bike route, earlier type unknown"
UNKNOWN_RANK, BLANK_RANK = 10, 20
PRE_2001 = 2001
"""The install year the City gives every bikeway installed before 2001."""

_TYPE_CASES = " ".join(f"WHEN {r} THEN '{k}'" for k, r in FACILITY_TYPES.items())


def bike_facility_sql(available: bool) -> str:
    """``bike_facility`` from the ``bike_lanes`` CTE joined as ``bl``: null
    when blank, and everywhere when the Cycling Network isn't built."""
    if not available:
        return "CAST(NULL AS VARCHAR)"
    return f"""CASE coalesce(bl.rank, 0) WHEN 0 THEN 'none'
                        WHEN {UNKNOWN_RANK} THEN '{UNKNOWN_EARLIER}'
                        {_TYPE_CASES}
                        END"""


def bike_lane_tables(
    con: duckdb.DuckDBPyConnection,
    segments: str,
    cycling_network: Path | None,
    facility_types: Path,
) -> None:
    """Create ``bike_facilities`` on ``con``: each approach leg's bikeways
    (``centreline_intersection_id``, ``approach``, ``bikeway_id``,
    ``installed``, ``changed``, ``change_year_unknown``, ``type_rank``), empty
    when ``cycling_network`` is None. ``segments`` is the Centreline segments
    relation. Raises BuildError if a bikeway's infrastructure value isn't in
    ``facility_types``."""
    if cycling_network is None:
        con.execute("""CREATE OR REPLACE TEMP TABLE bike_facilities (
            centreline_intersection_id BIGINT, approach VARCHAR, bikeway_id INTEGER,
            installed INTEGER, changed INTEGER, change_year_unknown BOOLEAN,
            type_rank INTEGER)""")
        return
    types = f"""read_csv({sql_string(facility_types)}, header = true,
        columns = {{'infrastructure': 'VARCHAR', 'facility_type': 'VARCHAR',
            'source': 'VARCHAR'}})"""
    network = f"read_parquet({sql_string(cycling_network)})"
    unmapped = con.execute(f"""
        SELECT DISTINCT infra_highorder FROM {network}
        WHERE infra_highorder NOT IN (SELECT infrastructure FROM {types})
            OR infra_highorder IS NULL
        """).fetchall()
    if unmapped:
        raise BuildError(
            f"Cycling Network infrastructure value(s) "
            f"{', '.join(repr(v) for (v,) in unmapped)} not in {facility_types}"
        )
    con.register("bike_legs_frame", legs(con, segments))
    ranks = " ".join(f"WHEN '{k}' THEN {r}" for k, r in FACILITY_TYPES.items())
    tolerance = MATCH_TOLERANCE_M
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE bike_facilities AS
        WITH leg AS (
            SELECT l.centreline_intersection_id, l.approach,
                ST_LineInterpolatePoint(line, 0.25) AS p1,
                ST_LineInterpolatePoint(line, 0.5) AS p2,
                ST_LineInterpolatePoint(line, 0.75) AS p3
            FROM bike_legs_frame AS l
            JOIN (
                SELECT centreline_segment_id,
                    {projected("ST_Dump(ST_LineMerge(geometry))[1].geom")} AS line
                FROM {segments}
            ) AS s USING (centreline_segment_id)
        ),
        bikeway AS (
            SELECT bikeway_id, installed,
                -- A year after the install year; 1 is a change with no year.
                greatest(
                    CASE WHEN upgraded > installed THEN upgraded END,
                    CASE WHEN TRY_CAST(converted AS INTEGER) > installed
                        THEN TRY_CAST(converted AS INTEGER) END) AS changed,
                coalesce(upgraded = 1, false) AS change_year_unknown,
                CASE t.facility_type {ranks} END AS type_rank,
                {projected("geometry")} AS xy
            FROM {network} AS b
            JOIN {types} AS t ON t.infrastructure = b.infra_highorder
        )
        SELECT leg.centreline_intersection_id, leg.approach, b.bikeway_id,
            b.installed, b.changed, b.change_year_unknown, b.type_rank
        FROM leg JOIN bikeway AS b ON ST_DWithin(b.xy, leg.p2, {tolerance})
        WHERE ST_DWithin(b.xy, leg.p1, {tolerance})
            AND ST_DWithin(b.xy, leg.p3, {tolerance})
            -- It runs along the leg: the points on it nearest the leg's
            -- quarter and three-quarter points are as far apart as half of
            -- theirs. A bikeway across a short leg is near both at one spot.
            AND ST_Distance(ST_ClosestPoint(b.xy, leg.p1),
                ST_ClosestPoint(b.xy, leg.p3))
                >= {ALONG_SHARE} * ST_Distance(leg.p1, leg.p3)
        """)
    con.unregister("bike_legs_frame")


def bike_lanes_cte() -> str:
    """The ``bike_lanes`` CTE: per intersection, count date and approach with
    a bikeway, ``rank``, the type's rank, ``UNKNOWN_RANK`` or ``BLANK_RANK``
    (null if every bikeway there is installed after the count), and
    ``known_from``, the year the deciding bikeway was installed or, if its type
    is known, last changed."""
    return f"""bike_lanes AS (
                    SELECT centreline_intersection_id, count_date, approach,
                        max(bikeway_rank) AS rank,
                        -- The latest year among bikeways of the same rank.
                        arg_max(known, bikeway_rank * 10000 + known) AS known_from
                    FROM (
                        SELECT c.centreline_intersection_id, c.count_date, f.approach,
                            CASE
                                WHEN f.installed IS NULL THEN {BLANK_RANK}
                                WHEN f.installed = {PRE_2001}
                                    AND year(c.count_date) <= {PRE_2001}
                                    THEN {BLANK_RANK}
                                WHEN year(c.count_date) < f.installed THEN NULL
                                WHEN year(c.count_date) = f.installed
                                    THEN {BLANK_RANK}
                                WHEN f.change_year_unknown THEN {UNKNOWN_RANK}
                                WHEN year(c.count_date) < f.changed THEN {UNKNOWN_RANK}
                                WHEN year(c.count_date) = f.changed THEN {BLANK_RANK}
                                ELSE f.type_rank
                            END AS bikeway_rank,
                            CASE WHEN bikeway_rank = {UNKNOWN_RANK} THEN f.installed
                                ELSE greatest(f.installed, f.changed) END AS known
                        FROM (SELECT DISTINCT centreline_intersection_id, count_date
                            FROM usable) AS c
                        JOIN bike_facilities AS f USING (centreline_intersection_id)
                    )
                    GROUP BY ALL
                )"""
