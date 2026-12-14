"""Study Area coverage summary, data-quality findings and coverage map (issue #9).

``coverage`` reads the marts (and the staged signals and phase events) that
``build`` wrote, plus the timing archive's checks log, and writes CSVs and a
PNG to an output directory.
"""

from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path

import duckdb
import matplotlib

matplotlib.use("Agg")  # files only, no display
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection

from traffic_sim.marts import FULL_TRAFFIC_SIGNAL, ROAD_CLASS_CODES, study_area_sql
from traffic_sim.pipeline import STUDY_AREA_FILE, connect
from traffic_sim.raw import SIGNAL_TIMING, SIGNAL_TIMING_CHECKS, BuildError
from traffic_sim.staging import sql_string

# shortcut: resolves only from a repo checkout (editable install); ship the query
# as package data if this is ever packaged.
SCREENING_QUERY = Path(__file__).resolve().parents[3] / "docs/queries/screening.sql"

LOCATION_MISMATCH_M = 100.0
"""An ID match further than this from its Centreline intersection is reported as
a data-quality finding (the match itself stands)."""

TABLES = {
    "signals": "marts/signals.parquet",
    "count_locations": "marts/count_locations.parquet",
    "unmatched_count_locations": "marts/unmatched_count_locations.parquet",
    "unmatched_signals": "marts/unmatched_signals.parquet",
    "centreline_intersections": "marts/centreline_intersections.parquet",
    "turning_volumes_15min": "marts/turning_volumes_15min.parquet",
    # The staged tables keep what the marts drop: NODE_ID, street names, the
    # timing log and road geometry for the map.
    "staged_signals": "staged/signals.parquet",
    "phase_events": "staged/phase_events.parquet",
    "centreline_segments": "staged/centreline_segments.parquet",
    "osm_ways": "staged/osm_ways.parquet",
    "osm_segment_ways": "staged/osm_segment_ways.parquet",
    "osm_turn_restrictions": "staged/osm_turn_restrictions.parquet",
}

OSM_TAGS = {
    # measure prefix: condition on a tag key ``k``
    "lanes": "k = 'lanes' OR k LIKE 'lanes:%'",
    "turn_lanes": "k LIKE 'turn:lanes%'",
    "parking": "k LIKE 'parking:%'",
    "maxspeed": "k LIKE 'maxspeed%'",
    "oneway": "k = 'oneway'",
}
"""The OpenStreetMap tags whose coverage is reported (#26): an approach has one
if its matched way has any key meeting the condition."""

FINDINGS_COLUMNS = [
    "finding",
    "px",
    "centreline_type",
    "centreline_id",
    "centreline_intersection_id",
    "location_name",
    "distance_m",
    "in_study_area",
]


def coverage(data_dir: Path, out_dir: Path, study_area: Path = STUDY_AREA_FILE) -> None:
    """Write ``coverage_summary.csv``, ``layout_flags_by_location.csv``,
    ``data_quality_findings.csv``, ``osm_coverage.csv`` and ``coverage_map.png``
    to ``out_dir``.

    ``data_dir`` holds ``raw/``, ``staged/`` and ``marts/`` as ``fetch`` and
    ``build`` leave them. Raises BuildError if a table is missing.
    """
    data_dir, out_dir = Path(data_dir), Path(out_dir)
    missing = [path for path in TABLES.values() if not (data_dir / path).is_file()]
    if missing:
        raise BuildError(
            f"missing {', '.join(missing)} under {data_dir}; run traffic-sim build"
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    with connect() as con:
        tables = {
            name: f"read_parquet({sql_string(data_dir / path)})"
            for name, path in TABLES.items()
        }
        provenance = provenance_text(con, tables)
        summary = summary_rows(con, tables, data_dir)
        write_csv(
            out_dir / "coverage_summary.csv",
            ["measure", "group", "value", "provenance"],
            [(*row, provenance) for row in summary],
        )
        flags = layout_flag_rows(con, tables)
        write_csv(
            out_dir / "layout_flags_by_location.csv",
            [
                "centreline_intersection_id",
                "location_name",
                "counts",
                "counts_during_construction",
                "counts_before_current_layout",
                "provenance",
            ],
            [(*row, provenance) for row in flags],
        )
        findings = finding_rows(con, tables)
        write_csv(
            out_dir / "data_quality_findings.csv",
            [*FINDINGS_COLUMNS, "provenance"],
            [(*row, provenance) for row in findings],
        )
        [(osm_provenance,)] = con.execute(f"""
            SELECT any_value(provenance) FROM {tables["osm_ways"]}
            """).fetchall()
        osm_provenance = "; ".join(
            f"{e['dataset']} {e['download_date']}" for e in osm_provenance or []
        )
        write_csv(
            out_dir / "osm_coverage.csv",
            ["measure", "group", "value", "provenance"],
            [
                (*row, f"{provenance}; {osm_provenance}")
                for row in osm_rows(con, tables)
            ],
        )
        draw_map(con, tables, study_area, out_dir / "coverage_map.png")


def write_csv(path: Path, header: list[str], rows: list[tuple]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows([[csv_value(value) for value in row] for row in rows])


def csv_value(value: object) -> object:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float):
        return round(value, 1)
    return value


def provenance_text(con: duckdb.DuckDBPyConnection, tables: dict[str, str]) -> str:
    """Every source dataset and download date behind the outputs, as one string.

    The signals mart's provenance already includes the TMC files and the
    Intersection File; the phase events add the timing snapshots.
    """
    [(entries,)] = con.execute(f"""
        SELECT list_sort(list_distinct(list_concat(
            (SELECT any_value(provenance) FROM {tables["signals"]}),
            (SELECT list_distinct(flatten(list(provenance)))
                FROM {tables["phase_events"]})
        )))
        """).fetchall()
    return "; ".join(f"{e['dataset']} {e['download_date']}" for e in entries)


def screening_sql(signals: str) -> str:
    """docs/queries/screening.sql, reading ``signals`` instead of its fixed path,
    so the headline counts exactly what the documented query returns."""
    query = SCREENING_QUERY.read_text().strip().removesuffix(";")
    path = "'data/marts/signals.parquet'"
    if path not in query:
        raise BuildError(f"{SCREENING_QUERY} no longer reads {path}; update coverage")
    return query.replace(path, signals)


def summary_rows(
    con: duckdb.DuckDBPyConnection, tables: dict[str, str], data_dir: Path
) -> list[tuple[str, str, object]]:
    """The Study Area coverage summary, one ``(measure, group, value)`` per row."""
    signals, volumes = tables["signals"], tables["turning_volumes_15min"]
    rows: list[tuple[str, str, object]] = []

    def add(measure: str, query: str) -> None:
        for result in con.execute(query).fetchall():
            group, value = result if len(result) == 2 else ("", result[0])
            rows.append((measure, "" if group is None else str(group), value))

    # Headline (ADR-0014 section 4): M is every full traffic signal in the Study
    # Area; N is what the documented screening query returns.
    add(
        "study_area_signals",
        f"SELECT count(*) FROM {signals} WHERE in_study_area AND {FULL_TRAFFIC_SIGNAL}",
    )
    screening = screening_sql(signals)
    add("screening_pass", f"SELECT count(*) FROM ({screening})")
    passing = {
        "screening_pass": "true",
        "screening_pass_current_layout": "NOT layout_assumed",
        "screening_pass_layout_assumed_only": "layout_assumed",
    }
    for measure, condition in passing.items():
        if measure != "screening_pass":
            add(measure, f"SELECT count(*) FILTER ({condition}) FROM ({screening})")
        # Percent of M, the Study Area full traffic signals.
        add(
            f"{measure}_percent",
            f"""SELECT 100.0 * count(*) FILTER ({condition}) / nullif((
                    SELECT count(*) FROM {signals}
                    WHERE in_study_area AND {FULL_TRAFFIC_SIGNAL}), 0)
                FROM ({screening})""",
        )
    add(
        "study_area_signals_by_signal_system",
        f"""SELECT coalesce(signal_system, 'None'), count(*) FROM {signals}
            WHERE in_study_area AND {FULL_TRAFFIC_SIGNAL}
            GROUP BY 1 ORDER BY 2 DESC, 1""",
    )

    counts = f"""(SELECT DISTINCT count_id, count_date, centreline_intersection_id,
            during_construction, current_layout, layout_history_known
        FROM {volumes} WHERE in_study_area)"""
    add("study_area_counts", f"SELECT count(*) FROM {counts}")
    add(
        "study_area_counts_by_year",
        f"SELECT year(count_date), count(*) FROM {counts} GROUP BY 1 ORDER BY 1",
    )
    add(
        "study_area_counted_intersections",
        f"SELECT count(DISTINCT centreline_intersection_id) FROM {counts}",
    )
    add(
        "study_area_counts_during_construction",
        f"SELECT count(*) FILTER (during_construction) FROM {counts}",
    )
    add(
        "study_area_counts_before_current_layout",
        f"SELECT count(*) FILTER (NOT current_layout) FROM {counts}",
    )
    add(
        "study_area_counts_history_unknown",
        f"SELECT count(*) FILTER (NOT layout_history_known) FROM {counts}",
    )

    add(
        "study_area_count_location_rejects",
        f"""SELECT reason, count(*) FROM {tables["unmatched_count_locations"]}
            WHERE in_study_area GROUP BY 1 ORDER BY 1""",
    )
    add(
        "study_area_signal_rejects",
        f"""SELECT u.reason, count(*) FROM {tables["unmatched_signals"]} AS u
            JOIN {signals} AS s USING (px)
            WHERE s.in_study_area GROUP BY 1 ORDER BY 1""",
    )

    checks = timing_checks(data_dir)
    rows.append(("timing_feed_checks", "", len(checks)))
    rows.append(
        ("timing_feed_snapshots", "", sum(r["result"] == "saved" for r in checks))
    )
    if checks:
        rows.append(("timing_feed_first_check", "", checks[0]["checked_on"]))
        rows.append(("timing_feed_last_check", "", checks[-1]["checked_on"]))
        changes = [r["checked_on"] for r in checks if r["result"] != "unchanged"]
        if changes:
            # The archive's own evidence; the feed may have been frozen longer.
            rows.append(("timing_feed_last_change_seen", "", changes[-1]))
    [(first, last)] = con.execute(
        f"SELECT min(event_date), max(event_date) FROM {tables['phase_events']}"
    ).fetchall()
    rows.append(
        ("timing_feed_event_dates", "", date_range(first, last)),
    )
    return rows


def osm_rows(
    con: duckdb.DuckDBPyConnection, tables: dict[str, str]
) -> list[tuple[str, str, object]]:
    """OpenStreetMap coverage of Study Area approaches (#26), by group: ``all``,
    ``signalized`` (the intersection has a full traffic signal) and the
    approach segment's Centreline road class. An approach is a road segment's
    end at a Study Area intersection; one with no matched way has no tags.
    Then the turn-restriction relations staged (inside the buffered bounding
    box) and those joined to a Study Area intersection."""
    shares = ",\n".join(
        f"100.0 * count(*) FILTER (list_any_value(list_filter("
        f"map_keys(tags), lambda k: {condition})) IS NOT NULL) / count(*) "
        f"AS {name}_percent"
        for name, condition in OSM_TAGS.items()
    )
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE approaches AS
        WITH ends AS (
            SELECT centreline_segment_id, road_class,
                unnest([from_intersection_id, to_intersection_id])
                    AS centreline_intersection_id
            FROM {tables["centreline_segments"]} WHERE {ROAD_CLASS_CODES}
        )
        SELECT e.*, m.osm_way_id, coalesce(w.tags, MAP {{}}) AS tags,
            e.centreline_intersection_id IN (
                SELECT centreline_intersection_id FROM {tables["signals"]}
                WHERE {FULL_TRAFFIC_SIGNAL}) AS signalized
        FROM ends AS e
        JOIN {tables["centreline_intersections"]} AS i
            USING (centreline_intersection_id)
        LEFT JOIN {tables["osm_segment_ways"]} AS m USING (centreline_segment_id)
        LEFT JOIN {tables["osm_ways"]} AS w USING (osm_way_id)
        WHERE i.in_study_area
        """)
    groups = [
        ("'all'", "true"),
        ("'signalized'", "signalized"),
        ("road_class", "true"),
    ]
    rows: list[tuple[str, str, object]] = []
    for group, condition in groups:
        result = con.execute(f"""
            SELECT {group} AS grp, count(*) AS approaches,
                100.0 * count(osm_way_id) / count(*) AS matched_percent,
                {shares}
            FROM approaches WHERE {condition}
            GROUP BY grp ORDER BY approaches DESC, grp
            """)
        names = [column[0] for column in result.description]
        for values in result.fetchall():
            for name, value in zip(names[1:], values[1:], strict=True):
                rows.append((name, str(values[0]), value))
    [(within, joined)] = con.execute(f"""
        SELECT count(*), count(*) FILTER (i.in_study_area)
        FROM {tables["osm_turn_restrictions"]} AS r
        LEFT JOIN {tables["centreline_intersections"]} AS i
            USING (centreline_intersection_id)
        """).fetchall()
    rows.append(("turn_restriction_relations", "within_buffer", within))
    rows.append(("turn_restriction_relations", "at_study_area_intersection", joined))
    return rows


def date_range(first: date | None, last: date | None) -> str | None:
    """``first to last``, one date if they match, or None if there are none."""
    if first is None:
        return None
    return str(first) if first == last else f"{first} to {last}"


def timing_checks(data_dir: Path) -> list[dict[str, str]]:
    """The timing archive's checks log (``fetch``), oldest first; empty if none."""
    path = data_dir / "raw" / SIGNAL_TIMING.name / SIGNAL_TIMING_CHECKS
    if not path.is_file():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return sorted(csv.DictReader(handle), key=lambda row: row["checked_on"])


def layout_flag_rows(
    con: duckdb.DuckDBPyConnection, tables: dict[str, str]
) -> list[tuple]:
    """Study Area intersections with counts during a Construction Period or
    before the current layout."""
    return con.execute(f"""
        WITH counts AS (
            SELECT DISTINCT count_id, centreline_intersection_id, location_name,
                count_date, during_construction, current_layout
            FROM {tables["turning_volumes_15min"]}
            WHERE in_study_area AND layout_history_known
        )
        SELECT centreline_intersection_id,
            arg_max(location_name, count_date),
            count(*),
            count(*) FILTER (during_construction),
            count(*) FILTER (NOT current_layout) AS before_current
        FROM counts
        GROUP BY 1
        HAVING count(*) FILTER (during_construction) > 0 OR before_current > 0
        ORDER BY 1
        """).fetchall()


def finding_rows(con: duckdb.DuckDBPyConnection, tables: dict[str, str]) -> list[tuple]:
    """Every cross-dataset mismatch, citywide, for reporting to the City.

    ``centreline_id`` is the published ID (a signal's ``NODE_ID``, a count's
    ``centreline_id``). ``distance_m`` is the distance to the matched
    intersection, or to the nearest one when the location is unmatched.
    """
    known = (
        f"(SELECT centreline_intersection_id FROM {tables['centreline_intersections']})"
    )
    signals = f"""(
        SELECT st.px, st.centreline_intersection_id AS centreline_id,
            nullif(concat_ws(' / ', st.main_street, st.side1_street), '')
                AS location_name,
            coalesce(st.midblock_route, '') <> '' AS midblock,
            s.centreline_intersection_id, s.match_method, s.in_study_area,
            coalesce(s.match_distance_m, u.nearest_distance_m) AS distance_m
        FROM {tables["staged_signals"]} AS st
        JOIN {tables["signals"]} AS s USING (px)
        LEFT JOIN {tables["unmatched_signals"]} AS u USING (px))"""
    locations = f"""(
        SELECT centreline_type, centreline_id, location_name, in_study_area,
            centreline_intersection_id, match_method, match_distance_m AS distance_m
        FROM {tables["count_locations"]}
        UNION ALL BY NAME
        SELECT centreline_type, centreline_id, location_name, in_study_area,
            NULL AS centreline_intersection_id, NULL AS match_method,
            nearest_distance_m AS distance_m
        FROM {tables["unmatched_count_locations"]})"""
    signal_columns = (
        "px, NULL::SMALLINT, centreline_id, centreline_intersection_id, "
        "location_name, distance_m, in_study_area"
    )
    location_columns = (
        "NULL::INTEGER, centreline_type, centreline_id, centreline_intersection_id, "
        "location_name, distance_m, in_study_area"
    )
    far = f"match_method = 'centreline_id' AND distance_m > {LOCATION_MISMATCH_M}"
    rows = con.execute(f"""
        SELECT * FROM (
            SELECT 1 AS rank, 'signal_no_node_id', {signal_columns} FROM {signals}
            WHERE centreline_id IS NULL AND NOT midblock
            UNION ALL
            SELECT 2, 'signal_node_id_not_in_intersection_file', {signal_columns}
            FROM {signals} WHERE centreline_id NOT IN {known}
            UNION ALL
            SELECT 3, 'count_location_id_not_in_intersection_file',
                {location_columns}
            FROM {locations}
            WHERE centreline_type = 2 AND centreline_id NOT IN {known}
            UNION ALL
            SELECT 4, 'signal_far_from_intersection', {signal_columns}
            FROM {signals} WHERE {far}
            UNION ALL
            SELECT 5, 'count_location_far_from_intersection', {location_columns}
            FROM {locations} WHERE {far}
        )
        ORDER BY 1, 3, 5  -- finding, px, centreline_id
        """).fetchall()
    return [row[1:] for row in rows]


# Reference palette (dataviz skill): an ordinal blue ramp for count age and the
# first three categorical slots, which stay apart under colour-vision deficiency.
SURFACE = "#fcfcfb"
TEXT = "#0b0b0b"
TEXT_SECONDARY = "#52514e"
ROADS = "#dcdad3"
NEUTRAL = "#b5b3ad"
YEAR_BINS = [
    (0, 2010, "2010 or earlier", "#86b6ef"),
    (2011, 2015, "2011 to 2015", "#5598e7"),
    (2016, 2020, "2016 to 2020", "#2a78d6"),
    (2021, 2023, "2021 to 2023", "#1c5cab"),
    (2024, 9999, "2024 or later", "#0d366b"),
]
LEGEND_BELOW = {"loc": "upper left", "bbox_to_anchor": (0, 0), "frameon": False}
SIGNAL_CLASSES = [
    # (label, colour, marker), drawn in this order; the signal_class SQL below
    # assigns each signal one of these labels.
    ("TransSuite, no qualifying count", NEUTRAL, "o"),
    ("Passes, layout assumed", "#1baf7a", "o"),
    ("Passes, TMC under current layout", "#2a78d6", "o"),
    ("SCATS, SCOOT or no system", "#eb6834", "^"),
]


def draw_map(
    con: duckdb.DuckDBPyConnection,
    tables: dict[str, str],
    study_area: Path,
    out: Path,
) -> None:
    """Two map panels (counted intersections by year of latest count; signals
    by screening result and signal system) over Study Area counts by year."""
    area = study_area_sql(study_area)
    outline = con.execute(f"""
        SELECT ST_AsGeoJSON(g) FROM (SELECT unnest(ST_Dump({area})).geom AS g)
        """).fetchall()
    rings = [json.loads(text)["coordinates"][0] for (text,) in outline]
    roads = con.execute(f"""
        SELECT ST_AsGeoJSON(geometry) FROM {tables["centreline_segments"]}
        -- expressways, arterials and the lake shore, for orientation
        WHERE road_class_code IN (201100, 201200, 201300, 206001)
            AND ST_Intersects(geometry, ST_Envelope({area}))
        """).fetchall()
    lines = []
    for (text,) in roads:
        geometry = json.loads(text)
        parts = geometry["coordinates"]
        lines.extend(parts if geometry["type"] == "MultiLineString" else [parts])

    counted = con.execute(f"""
        SELECT ST_X(any_value(location)), ST_Y(any_value(location)),
            year(max(count_date)) AS latest
        FROM {tables["turning_volumes_15min"]}
        WHERE in_study_area AND centreline_intersection_id IS NOT NULL
        GROUP BY centreline_intersection_id
        """).fetchall()
    signals = con.execute(f"""
        SELECT ST_X(location), ST_Y(location),
            CASE WHEN adaptive IS NOT false THEN 'SCATS, SCOOT or no system'
                WHEN px NOT IN (SELECT px FROM ({screening_sql(tables["signals"])}))
                    THEN 'TransSuite, no qualifying count'
                WHEN layout_assumed THEN 'Passes, layout assumed'
                ELSE 'Passes, TMC under current layout' END AS signal_class
        FROM {tables["signals"]}
        WHERE in_study_area AND {FULL_TRAFFIC_SIGNAL}
        """).fetchall()
    by_year = con.execute(f"""
        SELECT year(count_date), count(DISTINCT count_id)
        FROM {tables["turning_volumes_15min"]} WHERE in_study_area
        GROUP BY 1 ORDER BY 1
        """).fetchall()

    plt.rcParams.update(
        {
            "font.size": 9,
            "text.color": TEXT,
            "axes.labelcolor": TEXT_SECONDARY,
            "xtick.color": TEXT_SECONDARY,
            "ytick.color": TEXT_SECONDARY,
        }
    )
    figure = plt.figure(figsize=(12, 11.5), facecolor=SURFACE)
    grid = figure.add_gridspec(2, 2, height_ratios=[3, 1.1], hspace=0.35, wspace=0.04)
    left, right = figure.add_subplot(grid[0, 0]), figure.add_subplot(grid[0, 1])
    bars = figure.add_subplot(grid[1, :])

    for axes in (left, right):
        axes.set_facecolor(SURFACE)
        axes.add_collection(LineCollection(lines, colors=ROADS, linewidths=0.6))
        for ring in rings:
            axes.plot(*zip(*ring, strict=True), color=TEXT_SECONDARY, linewidth=1)
        lons = [lon for ring in rings for lon, _ in ring]
        lats = [lat for ring in rings for _, lat in ring]
        axes.set_xlim(min(lons) - 0.005, max(lons) + 0.005)
        axes.set_ylim(min(lats) - 0.005, max(lats) + 0.005)
        axes.set_aspect(1 / 0.7254)  # 1 / cos(43.7°): metres equal both ways
        axes.set_xticks([])
        axes.set_yticks([])
        for spine in axes.spines.values():
            spine.set_visible(False)

    for low, high, label, colour in YEAR_BINS:
        points = [(x, y) for x, y, year in counted if low <= year <= high]
        if points:
            xs, ys = zip(*points, strict=True)
            left.scatter(xs, ys, s=14, color=colour, edgecolors=SURFACE,
                         linewidths=0.4, label=f"{label} ({len(points)})")  # fmt: skip
    left.set_title(
        "Counted intersections, by year of latest TMC", loc="left", fontsize=11
    )
    if counted:
        left.legend(**LEGEND_BELOW)

    for label, colour, marker in SIGNAL_CLASSES:
        points = [(x, y) for x, y, signal_class in signals if signal_class == label]
        if points:
            xs, ys = zip(*points, strict=True)
            right.scatter(xs, ys, s=18, color=colour, marker=marker,
                          edgecolors=SURFACE, linewidths=0.4,
                          label=f"{label} ({len(points)})")  # fmt: skip
    right.set_title(
        f"Full traffic signals ({len(signals)}), by screening result",
        loc="left",
        fontsize=11,
    )
    handles, labels = right.get_legend_handles_labels()
    right.legend(handles[::-1], labels[::-1], **LEGEND_BELOW)

    years = [year for year, _ in by_year]
    colours = [
        next(c for low, high, _, c in YEAR_BINS if low <= year <= high)
        for year in years
    ]
    bars.set_facecolor(SURFACE)
    bars.bar(years, [n for _, n in by_year], color=colours, width=0.8)
    bars.set_title("Study Area TMCs by year", loc="left", fontsize=11)
    bars.grid(axis="y", color=ROADS, linewidth=0.6)
    bars.set_axisbelow(True)
    bars.tick_params(length=0)
    for spine in ("top", "right", "left"):
        bars.spines[spine].set_visible(False)
    bars.spines["bottom"].set_color(NEUTRAL)
    if years:
        bars.set_xlim(min(years) - 1, max(years) + 1)

    figure.savefig(out, dpi=150, facecolor=SURFACE, bbox_inches="tight")
    plt.close(figure)
