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
