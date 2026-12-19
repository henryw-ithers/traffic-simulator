"""Archived TTC timetables (issue #46): fetching them and the TTC trips marts.

``reference/ttc_gtfs_archive.csv`` lists the archived TTC GTFS feeds:
GTFS Data Exchange's S3 bucket (2009 to 2016), the Wayback Machine's captures
of the City's download URLs (2015 on) and of TransitFeeds' copies (2020).
``fetch_archive`` downloads each once into ``<raw_dir>/ttc-gtfs-archive/``.
``build_ttc_marts`` dates each timetable and counts the bus and streetcar trips
near counted intersections; ``examples.ttc_frequency`` picks a count's
timetable.
"""

from __future__ import annotations

import csv
import re
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from importlib.resources import files
from pathlib import Path

import duckdb

from traffic_sim.marts import projected
from traffic_sim.raw import (
    TTC_GTFS,
    TTC_GTFS_ZIP,
    BuildError,
    RawFile,
    Resource,
    Source,
    download_folder,
    downloads,
)
from traffic_sim.staging import provenance_sql, sql_string

# pipeline.REFERENCE_DIR; pipeline imports this module, so it is spelled out.
ARCHIVE_FILE = Path(str(files("traffic_sim") / "reference" / "ttc_gtfs_archive.csv"))
"""The archived feeds: ``filename, url, archive, archived_on, source``."""

TTC_GTFS_ARCHIVE = Source("ttc-gtfs-archive", ())


@dataclass(frozen=True)
class ArchivedFeed:
    filename: str
    url: str
    archive: str
    archived_on: date


def archived_feeds(path: Path | None = None) -> list[ArchivedFeed]:
    """The archive list (default: ``ARCHIVE_FILE``, looked up at call time so
    tests can point it at a fixture)."""
    with Path(path or ARCHIVE_FILE).open(newline="", encoding="utf-8") as handle:
        return [
            ArchivedFeed(
                row["filename"],
                row["url"],
                row["archive"],
                date.fromisoformat(row["archived_on"]),
            )
            for row in csv.DictReader(handle)
        ]


def is_gtfs_zip(path: Path) -> bool:
    """A whole zip with ``stop_times.txt``: the Wayback Machine cut some
    captures off at 1 MB."""
    if not zipfile.is_zipfile(path):
        return False
    with zipfile.ZipFile(path) as archive:
        return "stop_times.txt" in archive.namelist()


def fetch_archive(
    raw_dir: Path, today: date, download: Callable[[str, Path], None]
) -> list[str]:
    """Download each archived feed not yet on disk; an archived copy never
    changes, so one already downloaded is skipped even when forced. A download
    that fails or isn't a whole GTFS zip is not saved. Returns the failures'
    file names."""
    failed = []
    for feed in archived_feeds():
        if downloads(raw_dir, TTC_GTFS_ARCHIVE, Resource(feed.filename, "")):
            continue
        partial = raw_dir / TTC_GTFS_ARCHIVE.name / f"{feed.filename}.partial"
        partial.parent.mkdir(parents=True, exist_ok=True)
        print(f"fetching {feed.url} ...")
        try:
            download(feed.url, partial)
        except OSError as error:
            print(f"failed: {feed.url}: {error}")
        if partial.is_file() and is_gtfs_zip(partial):
            dest = download_folder(raw_dir, TTC_GTFS_ARCHIVE, today) / feed.filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            partial.replace(dest)
            print(f"wrote {dest} ({dest.stat().st_size:,} bytes)")
        else:
            partial.unlink(missing_ok=True)
            failed.append(feed.filename)
    if failed:
        print(
            f"{len(failed)} archived TTC timetable(s) didn't download as whole "
            f"GTFS zips; rerun fetch to retry: {', '.join(failed)}"
        )
    return failed


SURFACE_ROUTE = (
    "route_type IN ('0', '3') AND NOT regexp_matches(upper(coalesce("
    "route_long_name, '')), '^LINE \\d|SUBWAY|SCARBOROUGH RT') "
    "AND upper(coalesce(route_short_name, '')) <> 'SRT'"
)
"""SQL condition on a route: a bus or streetcar. The LRT lines (``Line 5
Eglinton``) are route type 0 like the streetcars, and 2012's Scarborough RT was
too, so they're named out."""

NEAR_M = 100.0
"""How far a stop may be from the intersection."""

DAY_TYPES = {"weekday": 3, "saturday": 6, "sunday": 7}
"""Service day types and the ISO weekday each is sampled on (Wednesday for
weekdays). Holidays run Sunday service."""

FILES = ("calendar.txt", "routes.txt", "trips.txt", "stop_times.txt", "stops.txt")


def gtfs_csv_sql(path: Path) -> str:
    """Read a GTFS file as text columns. The dialect is given, not sniffed: a
    stray trailing comma on one row (TransitFeeds' 2020-06-23 ``routes.txt``)
    defeats DuckDB's sniffer."""
    return (
        f"read_csv({sql_string(path)}, header = true, all_varchar = true, "
        "delim = ',', quote = '\"', strict_mode = false, null_padding = true)"
    )


def feed_copies(raw_dir: Path) -> list[RawFile]:
    """Every TTC GTFS on disk: each download of today's City feed and each
    archived copy."""
    found = downloads(raw_dir, TTC_GTFS, TTC_GTFS_ZIP)
    archive = raw_dir / TTC_GTFS_ARCHIVE.name
    for path in sorted(archive.glob("*/*.zip")):
        try:
            day = date.fromisoformat(path.parent.name)
        except ValueError:
            continue
        found.append(RawFile(path, TTC_GTFS_ARCHIVE, day))
    return found


def archived_on(raw: RawFile) -> date:
    """When the copy was archived: the date in its file name (the archive's
    date), else its download date (today's City feed)."""
    found = re.search(r"(\d{8})", raw.path.name)
    return datetime.strptime(found[1], "%Y%m%d").date() if found else raw.download_date


def sample_days(start: date, end: date) -> dict:
    """The day each service day type is sampled on: the first of its weekday,
    from the calendar's second day (so the previous day's after-midnight trips
    are in the calendar too) to its last, that isn't a holiday."""
    # The examples package imports pipeline, which imports this module.
    from traffic_sim.examples.calendar import ontario_holidays

    holidays = set()
    for year in range(start.year, end.year + 1):
        holidays |= ontario_holidays(year)
    days = {}
    for day_type, weekday in DAY_TYPES.items():
        day = start + timedelta(days=1)
        while day <= end and (day.isoweekday() != weekday or day in holidays):
            day += timedelta(days=1)
        if day <= end:
            days[day_type] = day
    return days


def build_ttc_marts(
    con: duckdb.DuckDBPyConnection, raw_dir: Path, marts_dir: Path
) -> tuple[Path, Path]:
    """Write ``marts/ttc_timetables.parquet`` and ``marts/ttc_trips.parquet``.

    A timetable is dated by its calendar's first day; of several copies with
    the same date, the one archived last is used. ``ttc_trips`` has the
    scheduled bus and streetcar trips calling at stops within ``NEAR_M`` of
    each counted intersection, by service day type and clock hour, on each
    type's sample day (``sample_days``). A trip counts once however many near
    stops it calls at; a stop time of 24:00 or later counts on the next day.
    Rows with no trips aren't written. Raises BuildError if a feed has no
    ``calendar.txt``.
    """
    hourly = sql_string(marts_dir / "turning_volumes_hourly.parquet")
    intersections = sql_string(marts_dir / "centreline_intersections.parquet")
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE ttc_counted AS
        SELECT centreline_intersection_id, {projected("location")} AS xy
        FROM read_parquet({intersections})
        WHERE centreline_intersection_id IN (
            SELECT centreline_intersection_id FROM read_parquet({hourly}))
        """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE ttc_trips (timetable_date DATE,
            centreline_intersection_id BIGINT, day_type VARCHAR, hour INTEGER,
            trips INTEGER)
        """)
    timetables = {}  # timetable date: (archived on, raw file, calendar span)
    for raw in feed_copies(raw_dir):
        with zipfile.ZipFile(raw.path) as archive:
            if "calendar.txt" not in archive.namelist():
                raise BuildError(f"{raw.path} has no calendar.txt")
            calendar = archive.read("calendar.txt")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "calendar.txt").write_bytes(calendar)
            [(start, end)] = con.execute(f"""
                SELECT min(strptime(start_date, '%Y%m%d')),
                    max(strptime(end_date, '%Y%m%d'))
                FROM {gtfs_csv_sql(Path(tmp) / "calendar.txt")}
                """).fetchall()
        start, end = start.date(), end.date()
        if start not in timetables or archived_on(raw) >= timetables[start][0]:
            timetables[start] = (archived_on(raw), raw, end)
    rows = []
    for start, (_, raw, end) in sorted(timetables.items()):
        days = sample_days(start, end)
        add_trips(con, raw, start, days)
        rows.append((start, raw, days))
    out_timetables = marts_dir / "ttc_timetables.parquet"
    out_trips = marts_dir / "ttc_trips.parquet"
    selects = [f"""SELECT DATE {sql_string(start.isoformat())} AS timetable_date,
            {sql_string(raw.path.name)} AS file,
            {sample_sql(days, "weekday")} AS weekday_sample,
            {sample_sql(days, "saturday")} AS saturday_sample,
            {sample_sql(days, "sunday")} AS sunday_sample,
            {provenance_sql(raw)} AS provenance""" for start, raw, days in rows]
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE ttc_timetables AS
        {" UNION ALL ".join(selects)}
        """)
    con.execute(
        f"COPY (SELECT * FROM ttc_timetables ORDER BY timetable_date) "
        f"TO {sql_string(out_timetables)} (FORMAT parquet)"
    )
    con.execute(f"""
        COPY (
            SELECT t.*, list_distinct(list_concat(p.provenance, s.provenance))
                AS provenance
            FROM ttc_trips AS t
            JOIN ttc_timetables AS p USING (timetable_date)
            CROSS JOIN (SELECT list_concat(
                (SELECT flatten(list(DISTINCT provenance))
                    FROM read_parquet({hourly})),
                (SELECT any_value(provenance) FROM read_parquet({intersections}))
            ) AS provenance) AS s
            ORDER BY ALL
        ) TO {sql_string(out_trips)} (FORMAT parquet)
        """)
    return out_timetables, out_trips


def sample_sql(days: dict, day_type: str) -> str:
    day = days.get(day_type)
    return f"DATE {sql_string(day.isoformat())}" if day else "NULL::DATE"


def add_trips(
    con: duckdb.DuckDBPyConnection, raw: RawFile, timetable_date: date, days: dict
) -> None:
    """Add one timetable's trips near counted intersections to ``ttc_trips``."""
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(raw.path) as archive:
        names = archive.namelist()
        for name in [*FILES, "calendar_dates.txt"]:
            if name in names:
                (Path(tmp) / name).write_bytes(archive.read(name))
        gtfs = {
            name.removesuffix(".txt"): gtfs_csv_sql(Path(tmp) / name) for name in FILES
        }
        if "calendar_dates.txt" in names:
            exceptions = gtfs_csv_sql(Path(tmp) / "calendar_dates.txt")
        else:
            exceptions = (
                "(SELECT NULL AS service_id, NULL AS date, NULL AS exception_type "
                "WHERE false)"
            )
        # The services running on each sample day (shift 0) and the day
        # before (shift 1), whose stop times from 24:00 fall on the sample day.
        active = " UNION ALL ".join(
            f"""SELECT '{day_type}' AS day_type, {shift} AS shift, service_id
            FROM (
                (SELECT service_id FROM {gtfs["calendar"]}
                WHERE strptime(start_date, '%Y%m%d') <= DATE '{on}'
                    AND strptime(end_date, '%Y%m%d') >= DATE '{on}'
                    AND {on.strftime("%A").lower()} = '1'
                UNION SELECT service_id FROM {exceptions}
                WHERE date = '{on:%Y%m%d}' AND exception_type = '1')
                EXCEPT SELECT service_id FROM {exceptions}
                WHERE date = '{on:%Y%m%d}' AND exception_type = '2'
            )"""
            for day_type, day in days.items()
            for shift, on in [(0, day), (1, day - timedelta(days=1))]
        )
        if not active:
            return
        con.execute(f"""
            INSERT INTO ttc_trips
            WITH near AS (
                SELECT s.stop_id, i.centreline_intersection_id
                FROM {gtfs["stops"]} AS s
                JOIN ttc_counted AS i ON ST_DWithin(i.xy,
                    {projected("ST_Point(CAST(s.stop_lon AS DOUBLE), "
                               "CAST(s.stop_lat AS DOUBLE))")}, {NEAR_M})
            ),
            calls AS (
                SELECT n.centreline_intersection_id, t.trip_id, t.service_id,
                    CAST(split_part(st.departure_time, ':', 1) AS INTEGER) AS h
                FROM {gtfs["stop_times"]} AS st
                JOIN near AS n USING (stop_id)
                JOIN {gtfs["trips"]} AS t USING (trip_id)
                JOIN {gtfs["routes"]} AS r USING (route_id)
                WHERE {SURFACE_ROUTE}
            )
            SELECT DATE '{timetable_date}', c.centreline_intersection_id,
                a.day_type, c.h - 24 * a.shift AS hour,
                count(DISTINCT c.trip_id) AS trips
            FROM calls AS c
            JOIN ({active}) AS a USING (service_id)
            WHERE c.h - 24 * a.shift BETWEEN 0 AND 23
            GROUP BY ALL
            """)
