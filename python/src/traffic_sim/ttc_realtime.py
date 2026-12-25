"""The collect-ttc command: record the 505 streetcar's live positions (ADR-0019).

The TTC's GTFS-Realtime feed has no public archive, so a day not saved is lost.
``collect`` polls the feed about every 30 seconds from ``start`` until
``until``, all day by default (amendment 1), and appends, for each poll, the route 505
vehicles to ``<raw_dir>/ttc-gtfs-realtime/<date>/positions.csv`` and one line
to ``polls.csv`` beside it: its time, outcome, how many vehicles the feed had
and how many were on route 505. A failed poll is logged and the next one goes
ahead, so gaps show in the log. Started again the same day, it appends.

Times are Toronto's (``poll_time`` with its UTC offset), and a day runs
midnight to midnight in Toronto. ``feed_timestamp`` is the feed's own
time for each position, in seconds since 1970 UTC, as published.
"""

from __future__ import annotations

import csv
import time
import urllib.request
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock
from pathlib import Path
from zoneinfo import ZoneInfo

from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2

TORONTO = ZoneInfo("America/Toronto")
FEED_URL = "https://bustime.ttc.ca/gtfsrt/vehicles"
SOURCE = "ttc-gtfs-realtime"
ROUTE = "505"
INTERVAL = timedelta(seconds=30)
START = clock(0)
UNTIL: clock | None = None
"""No end time: the end of the day, midnight."""
TIMEOUT_SECONDS = 20

POSITION_COLUMNS = [
    "poll_time",
    "vehicle_id",
    "trip_id",
    "route_id",
    "latitude",
    "longitude",
    "bearing",
    "feed_timestamp",
    "stop_id",
    "current_status",
]
POLL_COLUMNS = ["poll_time", "outcome", "feed_vehicles", "route_vehicles", "error"]

FeedGet = Callable[[str], bytes]
Now = Callable[[], datetime]
Sleep = Callable[[float], None]


def feed_get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "traffic-sim"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return response.read()


def route_positions(
    body: bytes, poll_time: datetime, route: str = ROUTE
) -> tuple[int, list[dict[str, object]]]:
    """How many vehicles the feed has, and the rows of those on ``route``.
    Raises DecodeError if ``body`` isn't a GTFS-Realtime feed."""
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(body)
    if not feed.HasField("header"):
        raise DecodeError("no feed header")
    status = gtfs_realtime_pb2.VehiclePosition.VehicleStopStatus
    rows = []
    vehicles = [e.vehicle for e in feed.entity if e.HasField("vehicle")]
    for vehicle in vehicles:
        if vehicle.trip.route_id != route:
            continue
        has = vehicle.HasField
        rows.append(
            {
                "poll_time": poll_time.isoformat(timespec="seconds"),
                "vehicle_id": vehicle.vehicle.id,
                "trip_id": vehicle.trip.trip_id,
                "route_id": vehicle.trip.route_id,
                "latitude": vehicle.position.latitude,
                "longitude": vehicle.position.longitude,
                "bearing": (
                    vehicle.position.bearing
                    if vehicle.position.HasField("bearing")
                    else ""
                ),
                "feed_timestamp": vehicle.timestamp if has("timestamp") else "",
                "stop_id": vehicle.stop_id if has("stop_id") else "",
                "current_status": (
                    status.Name(vehicle.current_status) if has("current_status") else ""
                ),
            }
        )
    return len(vehicles), rows


def append_rows(path: Path, columns: list[str], rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, columns)
        if new:
            writer.writeheader()
        writer.writerows(rows)


def poll(raw_dir: Path, poll_time: datetime, get: FeedGet = feed_get) -> str:
    """One poll: appends its positions and its log line; returns the outcome."""
    poll_time = poll_time.astimezone(TORONTO)
    folder = raw_dir / SOURCE / poll_time.date().isoformat()
    log = {"poll_time": poll_time.isoformat(timespec="seconds"), "error": ""}
    try:
        feed_vehicles, rows = route_positions(get(FEED_URL), poll_time)
    except (OSError, DecodeError) as error:  # URLError and timeouts are OSErrors
        log |= {"outcome": "failed", "feed_vehicles": "", "route_vehicles": ""}
        log["error"] = f"{type(error).__name__}: {error}"[:300]
    else:
        append_rows(folder / "positions.csv", POSITION_COLUMNS, rows)
        log |= {
            "outcome": "ok",
            "feed_vehicles": feed_vehicles,
            "route_vehicles": len(rows),
        }
    append_rows(folder / "polls.csv", POLL_COLUMNS, [log])
    return str(log["outcome"])


def collect(
    raw_dir: Path,
    start: clock = START,
    until: clock | None = UNTIL,
    get: FeedGet = feed_get,
    now: Now = lambda: datetime.now(TORONTO),
    sleep: Sleep = time.sleep,
) -> int:
    """Poll every ``INTERVAL`` from ``start`` (waiting for it) until ``until``,
    today in Toronto, or until midnight if ``until`` is None. Returns the number
    of polls; 0 if the end has already passed."""

    def utc_now() -> datetime:
        return now().astimezone(UTC)

    def utc(day: date, at: clock) -> datetime:
        return datetime.combine(day, at, TORONTO).astimezone(UTC)

    # In UTC, so the days the clocks change are 23 or 25 hours long.
    today = now().astimezone(TORONTO).date()
    begin = utc(today, start)
    end = utc(today, until) if until else utc(today + timedelta(days=1), clock(0))
    if utc_now() < begin:
        sleep(max(0.0, (begin - utc_now()).total_seconds()))
    polls = 0
    slot = max(begin, utc_now())
    while slot < end:
        poll(raw_dir, now(), get)
        polls += 1
        # The next 30-second slot after this poll, so a slow poll doesn't drift.
        while slot <= utc_now():
            slot += INTERVAL
        if slot < end:
            sleep(max(0.0, (slot - utc_now()).total_seconds()))
    return polls
