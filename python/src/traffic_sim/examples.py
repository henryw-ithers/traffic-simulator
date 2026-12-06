"""The Volume Model's examples (issue #14): one row per usable hourly movement.

``examples`` reads the marts (and the staged Centreline segments) that ``build``
wrote and writes ``examples.parquet`` and ``examples_dropped.csv``.
"""

from __future__ import annotations

import csv
from pathlib import Path

from traffic_sim.marts import FULL_TRAFFIC_SIGNAL
from traffic_sim.pipeline import connect
from traffic_sim.raw import BuildError
from traffic_sim.staging import sql_string

TABLES = {
    "hourly": "marts/turning_volumes_hourly.parquet",
    "intersections": "marts/centreline_intersections.parquet",
    "signals": "marts/signals.parquet",
    "segments": "staged/centreline_segments.parquet",
}

ROAD_CLASS_CODES = "road_class_code BETWEEN 201100 AND 201899"
"""Centreline feature codes that are roads (201xxx); railways, rivers, trails and
the like don't make an intersection leg."""

PEAK = "isodow(h.count_date) <= 5 AND hour(h.hour_start) IN (7, 8, 9, 16, 17, 18)"
"""``is_peak``: a weekday hour starting 07:00 to 09:00 (AM peak) or 16:00 to
18:00 (PM peak)."""

# Ontario declared a provincial COVID-19 emergency on 2020-03-17 (Order in
# Council 518/2020, https://www.ontario.ca/orders-in-council/oc-5182020). The
# end, 2021-12-31, is Henry's call (2026-12-04), not a legal date.
PANDEMIC = "h.count_date BETWEEN DATE '2020-03-17' AND DATE '2021-12-31'"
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

SIGNALIZED = f"s.signal_system IS NOT NULL AND {FULL_TRAFFIC_SIGNAL}"
"""``is_signalized`` (D6 on #13): the intersection has a full traffic signal on a
signal system. False, not null, where there's no signal."""


def examples(data_dir: Path, out_dir: Path) -> dict[str, int]:
    """Write ``out_dir/examples.parquet`` and ``out_dir/examples_dropped.csv``.

    Returns the rows dropped by each filter, in ``FILTERS`` order, then the
    number of examples written under ``examples``.

    ``data_dir`` holds ``staged/`` and ``marts/`` as ``build`` leaves them.
    Raises BuildError if a table is missing.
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
    with connect() as con:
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
                (SELECT any_value(provenance) FROM {t["signals"]})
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
                    SELECT * FROM {t["hourly"]} WHERE NOT ({" OR ".join(failed)})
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
                extra AS ({sources_sql})
                SELECT h.count_id, h.count_date, h.centreline_intersection_id,
                    h.in_study_area,
                    CAST(hour(h.hour_start) AS INTEGER) AS hour,
                    CAST(isodow(h.count_date) AS INTEGER) AS day_of_week,
                    CAST(month(h.count_date) AS INTEGER) AS month,
                    CAST(year(h.count_date) AS INTEGER) AS year,
                    {PEAK} AS is_peak,
                    {PANDEMIC} AS pandemic_period,
                    h.approach, h.movement,
                    r.highest_road_class, r.lowest_road_class, r.leg_count,
                    {ROAD_CLASS_GROUP} AS road_class_group,
                    s.signal_system, s.control_mode,
                    {SIGNALIZED} AS is_signalized,
                    ST_X(i.location) AS longitude, ST_Y(i.location) AS latitude,
                    date_diff('day', p.previous_count_date, h.count_date) / 365.25
                        AS years_since_last_count,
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
