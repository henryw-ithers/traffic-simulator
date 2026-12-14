"""Lanes per approach, and what curb parking does to them (issue #31, group 1 on #25).

An approach's **leg** is the Centreline road segment leaving the intersection
on that compass side (the one nearest the side's axis when two do, as for
same-street neighbours). Its OpenStreetMap road is the one ``build`` matched
to the segment (``staged/osm_segment_ways``).

- ``approach_lanes``: lanes carrying traffic towards the intersection, from
  ``lanes:forward`` or ``lanes:backward`` (whichever runs towards it), else
  half of ``lanes`` less any centre turn lanes; on a one-way road, all of
  ``lanes``, or 0 if it runs away from the intersection.
- ``through_lanes``, ``left_turn_lanes``, ``right_turn_lanes``: lanes of the
  approach's ``turn:lanes`` marked for each movement (a lane can serve two);
  an unmarked lane counts as through. Unknown without ``turn:lanes``.
- **Curb parking** on the side traffic keeps to (the right): where it's
  allowed it takes a lane, except during weekday no-stopping hours. Filled
  from OSM ``parking:*`` tags; else from the researched by-law rules
  (``reference/rush_hour_no_stopping.csv``); else, in ``examples``, from the
  defaults by road class (``reference/lane_defaults_by_road_class.csv``).

These are today's lanes. Counts before a recorded layout change never become
examples (``before_current_layout``), and the leak audit checks it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import duckdb
import pandas as pd

from traffic_sim.compass import SIDE_NAMES, SIDES, TURN_STEPS, exit_side, off_axis, side
from traffic_sim.marts import ROAD_CLASS_CODES, projected
from traffic_sim.network_features import segment_ends
from traffic_sim.staging import sql_string

CURB = {a: SIDE_NAMES[exit_side(a, TURN_STEPS["right"])] for a in SIDES}
"""The curb traffic on each approach keeps to, the side a right turn leaves on:
a southbound car on the N approach drives along the street's west side."""

ON_CARRIAGEWAY = {
    "lane", "yes", "parallel", "diagonal", "perpendicular", "half_on_kerb", "marked"
}  # fmt: skip
"""OSM ``parking:<side>`` values for cars parked in the roadway; ``street_side``,
``on_kerb`` and ``separate`` park off it, ``no`` and the like not at all."""

NO_PARKING = {"no", "no_parking", "no_stopping", "no_standing"}
NO_STOPPING = ("no_stopping", "no_standing")
WEEKDAY_PERIOD = re.compile(r"(\d\d):(\d\d)-(\d\d):(\d\d)")

LEFT = {"left", "slight_left", "sharp_left"}
RIGHT = {"right", "slight_right", "sharp_right"}


def legs(con: duckdb.DuckDBPyConnection, segments: str) -> pd.DataFrame:
    """Each intersection's approach legs: ``centreline_intersection_id``,
    ``approach`` (N, E, S or W) and ``centreline_segment_id``."""
    ends = segment_ends(con, segments, ROAD_CLASS_CODES)
    rows = [
        (node, side(bearing), off_axis(bearing), r.segment)
        for r in ends.itertuples(index=False) if r.a != r.b
        for node, bearing in ((r.a, r.a_bearing), (r.b, r.b_bearing))
    ]  # fmt: skip
    frame = pd.DataFrame(
        rows,
        columns=["centreline_intersection_id", "approach", "off_axis",
                 "centreline_segment_id"],
    )  # fmt: skip
    return (
        frame.sort_values(["off_axis", "centreline_segment_id"])
        .drop_duplicates(["centreline_intersection_id", "approach"])
        .drop(columns="off_axis")
    )


def hours_mask(text: str | None) -> int:
    """Bit h set where hour h's middle (h:30) falls in one of the text's
    ``HH:MM-HH:MM`` periods."""
    mask = 0
    for h1, m1, h2, m2 in WEEKDAY_PERIOD.findall(text or ""):
        start, end = int(h1) + int(m1) / 60, int(h2) + int(m2) / 60
        mask |= sum(1 << h for h in range(24) if start <= h + 0.5 < end)
    return mask


def osm_parking(tags: dict[str, str], curb: str) -> tuple[bool, int] | None:
    """Whether curb parking takes a lane, and its weekday no-stopping hours,
    from the way's ``parking:*`` tags on ``curb`` (``left`` or ``right``), or
    None if they say nothing."""

    def tag(*keys: str) -> str | None:
        return next((tags[k] for k in keys if k in tags), None)

    value = tag(f"parking:{curb}", "parking:both", f"parking:lane:{curb}",
                "parking:lane:both")  # fmt: skip
    if value is None:
        return None
    allowed = value in ON_CARRIAGEWAY
    if tag(f"parking:{curb}:restriction", "parking:both:restriction") in NO_PARKING:
        allowed = False
    condition = tag(f"parking:condition:{curb}", "parking:condition:both")
    interval = tag(*(f"parking:condition:{s}:time_interval" for s in (curb, "both")))
    if condition in NO_PARKING and interval is None:
        allowed = False
    conditional = tag(*(f"parking:{s}:restriction:conditional" for s in (curb, "both")))
    # shortcut: weekday (Mo-Fr) hours only; other OSM opening_hours forms are
    # ignored. Upgrade if conditional parking tags become common.
    periods = [
        text for text in (
            conditional if (conditional or "").startswith(NO_STOPPING) else None,
            interval if condition in NO_STOPPING else None,
        ) if text and "Mo-Fr" in text
    ]  # fmt: skip
    return allowed, hours_mask(" ".join(periods))


def osm_lanes(tags: dict[str, str], forward_in: bool) -> dict:
    """The approach's lanes from its way's tags; ``forward_in`` says whether
    the way's direction runs towards the intersection."""

    def number(key: str) -> int | None:
        try:
            return int(tags[key])
        except (KeyError, ValueError):
            return None

    oneway = tags.get("oneway")
    if oneway in ("yes", "true", "1", "-1"):
        forward = oneway != "-1"
        if forward != forward_in:  # it only runs away from the intersection
            return {"approach_lanes": 0, "curb": None, "turn": None}
        lanes, turn = number("lanes"), tags.get("turn:lanes")
    else:
        forward = forward_in
        direction = "forward" if forward else "backward"
        lanes, turn = number(f"lanes:{direction}"), tags.get(f"turn:lanes:{direction}")
        if lanes is None and (total := number("lanes")) is not None:
            lanes = max(1, (total - (number("lanes:both_ways") or 0)) // 2)
    return {
        "approach_lanes": lanes,
        "curb": "right" if forward else "left",
        "turn": turn,
    }


def turn_counts(turn: str | None) -> dict[str, int | None]:
    marked = [set(lane.split(";")) for lane in turn.split("|")] if turn else None
    return {
        "through_lanes": None if marked is None else sum(
            "through" in lane or lane <= {"", "none"} for lane in marked),
        "left_turn_lanes": None if marked is None else sum(
            bool(lane & LEFT) for lane in marked),
        "right_turn_lanes": None if marked is None else sum(
            bool(lane & RIGHT) for lane in marked),
    }  # fmt: skip


def approach_lanes(
    con: duckdb.DuckDBPyConnection, t: dict[str, str], rush_hour: Path
) -> pd.DataFrame:
    """One row per approach leg: ``road_class``, the lane counts, and curb
    parking (``curb_parking``, ``no_stopping_hours`` as ``hours_mask`` bits,
    ``parking_source`` ``osm`` or ``bylaw``), null where neither source says.

    ``t`` names the ``segments``, ``intersections``, ``segment_ways`` and
    ``ways`` relations.
    """
    leg = legs(con, t["segments"])  # noqa: F841 (read by DuckDB)
    curb = " ".join(f"WHEN '{a}' THEN '{s}'" for a, s in CURB.items())
    found = con.sql(f"""
        WITH seg AS (
            SELECT centreline_segment_id, street_name, road_class,
                ST_LineInterpolatePoint(ST_Dump(ST_LineMerge(geometry))[1].geom, 0.5)
                    AS mid
            FROM {t["segments"]}
        ),
        here AS (
            SELECT leg.*, seg.street_name, seg.road_class, seg.mid, i.location,
                CASE leg.approach {curb} END AS curb_side
            FROM leg
            JOIN seg USING (centreline_segment_id)
            JOIN {t["intersections"]} AS i USING (centreline_intersection_id)
        ),
        rules AS (
            SELECT r.street, r.side, r.no_stopping,
                {projected("a.location")} AS a, {projected("b.location")} AS b
            FROM read_csv({sql_string(rush_hour)}, all_varchar = true) AS r
            JOIN {t["intersections"]} AS a
                ON a.centreline_intersection_id = CAST(r.from_intersection_id AS BIGINT)
            JOIN {t["intersections"]} AS b
                ON b.centreline_intersection_id = CAST(r.to_intersection_id AS BIGINT)
        ),
        -- A rule covers a leg on its street whose middle lies between its limits.
        bylaw AS (
            SELECT h.centreline_intersection_id, h.approach,
                string_agg(r.no_stopping, ';') AS no_stopping
            FROM here AS h
            JOIN rules AS r
                ON r.street = h.street_name AND r.side IN ('Both', h.curb_side)
            WHERE ((ST_X({projected("h.mid")}) - ST_X(r.a)) * (ST_X(r.b) - ST_X(r.a))
                + (ST_Y({projected("h.mid")}) - ST_Y(r.a)) * (ST_Y(r.b) - ST_Y(r.a)))
                / ((ST_X(r.b) - ST_X(r.a)) ^ 2 + (ST_Y(r.b) - ST_Y(r.a)) ^ 2)
                BETWEEN 0 AND 1
            GROUP BY ALL
        )
        SELECT h.centreline_intersection_id, h.approach, h.road_class,
            CAST(w.tags AS JSON) AS tags,
            -- Plain GEOMETRY: an empty osm_ways reads back as BLOB.
            ST_LineLocatePoint(CAST(w.geometry AS GEOMETRY),
                CAST(h.location AS GEOMETRY))
                > ST_LineLocatePoint(CAST(w.geometry AS GEOMETRY),
                    CAST(h.mid AS GEOMETRY)) AS forward_in,
            bylaw.no_stopping
        FROM here AS h
        LEFT JOIN {t["segment_ways"]} AS m USING (centreline_segment_id)
        LEFT JOIN {t["ways"]} AS w USING (osm_way_id)
        LEFT JOIN bylaw USING (centreline_intersection_id, approach)
        """).fetchall()
    rows = []
    for intersection, approach, road_class, tags, forward_in, no_stopping in found:
        tags = json.loads(tags) if tags else {}
        lanes = (
            osm_lanes(tags, forward_in)
            if tags
            else {"approach_lanes": None, "curb": None, "turn": None}
        )
        parking = osm_parking(tags, lanes["curb"]) if lanes["curb"] else None
        source = "osm"
        if parking is None and no_stopping is not None:
            # Chapter 950 § 950-400D(5): unsigned curbs allow parking.
            parking, source = (True, hours_mask(no_stopping)), "bylaw"
        rows.append({
            "centreline_intersection_id": intersection,
            "approach": approach,
            "road_class": road_class,
            "approach_lanes": lanes["approach_lanes"],
            **turn_counts(lanes["turn"]),
            "curb_parking": None if parking is None else parking[0],
            "no_stopping_hours": None if parking is None else parking[1],
            "parking_source": None if parking is None else source,
        })  # fmt: skip
    return pd.DataFrame(
        rows,
        columns=["centreline_intersection_id", "approach", "road_class",
                 "approach_lanes", "through_lanes", "left_turn_lanes",
                 "right_turn_lanes", "curb_parking", "no_stopping_hours",
                 "parking_source"],
    ).astype({"approach_lanes": "Int64", "through_lanes": "Int64",
              "left_turn_lanes": "Int64", "right_turn_lanes": "Int64",
              "curb_parking": "boolean", "no_stopping_hours": "Int64"})  # fmt: skip
