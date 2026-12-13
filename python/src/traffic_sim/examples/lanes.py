"""Lane features (issue #31, group 1 of #25): the approach's lane counts from
today's OpenStreetMap (``traffic_sim.lanes``), and ``effective_lanes``, less
a lane where curb parking takes one, with defaults by road class where OSM and
the by-law are silent.

``lane_tables`` registers the relation ``lanes``, one row per approach leg;
``defaults_cte`` gives the ``defaults`` CTE; ``EFFECTIVE_LANES`` is the
column's expression over them, ``holidays`` (``calendar``) and the example.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from traffic_sim.lanes import approach_lanes
from traffic_sim.pipeline import REFERENCE_DIR
from traffic_sim.staging import sql_string

RUSH_HOUR_FILE = REFERENCE_DIR / "rush_hour_no_stopping.csv"
"""Researched weekday no-stopping hours from the traffic and parking by-law."""
LANE_DEFAULTS_FILE = REFERENCE_DIR / "lane_defaults_by_road_class.csv"
"""Lanes and curb parking by road class, where OSM and the by-law are silent."""

EFFECTIVE_LANES = """CASE WHEN coalesce(ln.approach_lanes, d.lanes_per_direction) = 0
                        THEN 0
                        ELSE greatest(1,
                            coalesce(ln.approach_lanes, d.lanes_per_direction)
                            - CASE WHEN coalesce(ln.curb_parking, d.curb_parking)
                                AND NOT (isodow(h.count_date) <= 5
                                    AND h.count_date NOT IN (SELECT day FROM holidays)
                                    AND (coalesce(ln.no_stopping_hours, 0)
                                        >> hour(h.hour_start)) & 1 = 1)
                                THEN 1 ELSE 0 END)
                        END"""
"""``effective_lanes``: parking takes a lane where allowed, except in
no-stopping hours on weekdays other than public holidays; a lane is always
left."""


def lane_tables(
    con: duckdb.DuckDBPyConnection, t: dict[str, str], rush_hour: Path
) -> None:
    """Register ``lanes`` on ``con``. ``t`` names the ``segments``,
    ``intersections``, ``segment_ways`` and ``ways`` relations; ``rush_hour``
    is the by-law's no-stopping file."""
    con.register("lanes", approach_lanes(con, t, rush_hour))


def defaults_cte() -> str:
    """The ``defaults`` CTE: lanes and curb parking by road class."""
    return f"""defaults AS (
                    SELECT * FROM read_csv({sql_string(LANE_DEFAULTS_FILE)},
                        columns = {{'road_class': 'VARCHAR',
                            'lanes_per_direction': 'INTEGER',
                            'curb_parking': 'BOOLEAN', 'source': 'VARCHAR'}})
                )"""
