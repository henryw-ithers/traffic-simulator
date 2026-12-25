"""A hand-made TTC GTFS zip, with the columns and stop names the TTC publishes."""

import csv
import io
import zipfile
from pathlib import Path

GTFS_PACKAGE = "ttc-routes-and-schedules"
GTFS_ZIP = "opendata_ttc_schedules.zip"
GTFS_DATE = "2026-12-08"

# (route short name, route long name, route type)
ROUTES = [
    ("1", "Line 1 (Yonge-University)", "1"),
    ("2", "Line 2 (Bloor - Danforth)", "1"),
    ("5", "Line 5 Eglinton", "0"),
    ("504", "King", "0"),
]


def table(header: list[str], rows: list[list]) -> str:
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return text.getvalue()


CALENDAR_HEADER = ["service_id", "monday", "tuesday", "wednesday", "thursday",
                   "friday", "saturday", "sunday", "start_date",
                   "end_date"]  # fmt: skip


def write_timetable(
    path: Path,
    calendar: list[tuple[str, str, str, str]],
    routes: list[tuple[str, str, str]],
    stops: list[tuple[str, float, float]],
    trips: list[tuple[str, str, str, list[tuple[str, str]]]],
    calendar_dates: list[tuple[str, str, str]] = (),
) -> Path:
    """A GTFS zip as the TTC's archived feeds have it.

    ``calendar``: (service ID, days as seven 0/1 characters from Monday, start
    and end as YYYYMMDD); ``routes``: (short name, long name, route type);
    ``stops``: (stop ID, longitude, latitude); ``trips``: (trip ID, route short
    name, service ID, [(stop ID, departure time)]); ``calendar_dates``:
    (service ID, YYYYMMDD, exception type).
    """
    files = {
        "calendar.txt": table(
            CALENDAR_HEADER,
            [[service, *days, start, end] for service, days, start, end in calendar],
        ),
        "calendar_dates.txt": table(["service_id", "date", "exception_type"],
                                    [list(row) for row in calendar_dates]),
        "routes.txt": table(
            ["route_id", "agency_id", "route_short_name", "route_long_name",
             "route_desc", "route_type", "route_url", "route_color",
             "route_text_color"],
            [[short, "1", short, long_name, "", kind, "", "", ""]
             for short, long_name, kind in routes],
        ),
        "trips.txt": table(["route_id", "service_id", "trip_id"],
                           [[route, service, trip]
                            for trip, route, service, _ in trips]),
        "stop_times.txt": table(
            ["trip_id", "arrival_time", "departure_time", "stop_id",
             "stop_sequence"],
            [[trip, time, time, stop, str(n + 1)]
             for trip, _, _, calls in trips
             for n, (stop, time) in enumerate(calls)],
        ),
        "stops.txt": table(
            ["stop_id", "stop_code", "stop_name", "stop_desc", "stop_lat",
             "stop_lon"],
            [[stop, stop, f"Stop {stop}", "", lat, lon]
             for stop, lon, lat in stops],
        ),
    }  # fmt: skip
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return path


def write_gtfs(raw_dir: Path, stops: list[tuple[str, str, float, float]] = ()) -> Path:
    """``stops``: (route short name, stop name, longitude, latitude); each route
    gets one trip calling at its stops."""
    trips = [[short, f"trip-{short}", "1"] for short, _, _ in ROUTES]
    stop_rows = [
        [str(i), str(i), name, "", lat, lon, "", "", "", "", "", "1"]
        for i, (_, name, lon, lat) in enumerate(stops)
    ]
    stop_times = [
        [f"trip-{route}", "08:00:00", "08:00:00", str(i), str(i + 1)]
        for i, (route, _, _, _) in enumerate(stops)
    ]
    files = {
        # Service 1 runs every day of the board period the feed was dated in.
        "calendar.txt": table(CALENDAR_HEADER,
                              [["1", *["1"] * 7, "20261101", "20261221"]]),
        "routes.txt": table(
            ["route_id", "agency_id", "route_short_name", "route_long_name",
             "route_desc", "route_type", "route_url", "route_color",
             "route_text_color"],
            [[short, "1", short, long_name, "", kind, "", "", ""]
             for short, long_name, kind in ROUTES],
        ),
        "trips.txt": table(["route_id", "service_id", "trip_id"],
                           [[r, s, t] for r, t, s in trips]),
        "stop_times.txt": table(
            ["trip_id", "arrival_time", "departure_time", "stop_id",
             "stop_sequence"],
            stop_times,
        ),
        "stops.txt": table(
            ["stop_id", "stop_code", "stop_name", "stop_desc", "stop_lat",
             "stop_lon", "zone_id", "stop_url", "location_type", "parent_station",
             "stop_timezone", "wheelchair_boarding"],
            stop_rows,
        ),
    }  # fmt: skip
    folder = raw_dir / GTFS_PACKAGE / GTFS_DATE
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / GTFS_ZIP
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return path
