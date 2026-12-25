"""The 505 streetcar collector (ADR-0019), on a feed built like the TTC's."""

import csv
from datetime import UTC, datetime, timedelta, timezone
from datetime import time as clock
from pathlib import Path
from zoneinfo import ZoneInfo

from google.transit import gtfs_realtime_pb2

from traffic_sim.ttc_realtime import FEED_URL, collect, poll, route_positions

TORONTO = timezone(timedelta(hours=-5))


def feed() -> bytes:
    """Like the TTC's: two 505 cars, one other route, one car with no trip."""
    message = gtfs_realtime_pb2.FeedMessage()
    message.header.gtfs_realtime_version = "2.0"
    message.header.timestamp = 1798181914
    cars = [
        ("4428", "68532020", "505", "18731", True),
        ("4401", "68532100", "505", "", False),
        ("4500", "68000001", "504", "18000", True),
        ("4600", "", "", "", False),
    ]
    for vehicle_id, trip_id, route_id, stop_id, incoming in cars:
        vehicle = message.entity.add(id=vehicle_id).vehicle
        vehicle.vehicle.id = vehicle_id
        if trip_id:
            vehicle.trip.trip_id = trip_id
            vehicle.trip.route_id = route_id
        vehicle.position.latitude = 43.6561
        vehicle.position.longitude = -79.4523
        vehicle.position.bearing = 349
        vehicle.timestamp = 1798181899
        if stop_id:
            vehicle.stop_id = stop_id
        if incoming:
            vehicle.current_status = vehicle.INCOMING_AT
    return message.SerializeToString()


def read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as rows:
        return list(csv.DictReader(rows))


def test_only_route_505_is_kept_with_blanks_for_what_the_feed_omits() -> None:
    at = datetime(2026, 12, 25, 6, 0, 30, tzinfo=TORONTO)
    feed_vehicles, rows = route_positions(feed(), at)
    assert feed_vehicles == 4
    assert [row["vehicle_id"] for row in rows] == ["4428", "4401"]
    assert rows[0] | {"latitude": 0, "longitude": 0} == {
        "poll_time": "2026-12-25T06:00:30-05:00",
        "vehicle_id": "4428",
        "trip_id": "68532020",
        "route_id": "505",
        "latitude": 0,
        "longitude": 0,
        "bearing": 349.0,
        "feed_timestamp": 1798181899,
        "stop_id": "18731",
        "current_status": "INCOMING_AT",
    }
    assert rows[1]["stop_id"] == rows[1]["current_status"] == ""


def test_a_failed_poll_is_logged_and_saves_no_positions(tmp_path: Path) -> None:
    at = datetime(2026, 12, 25, 6, 0, tzinfo=TORONTO)

    def down(url: str) -> bytes:
        raise TimeoutError("timed out")

    assert poll(tmp_path, at, lambda url: b"<html>not a feed</html>") == "failed"
    assert poll(tmp_path, at, down) == "failed"
    folder = tmp_path / "ttc-gtfs-realtime" / "2026-12-25"
    assert not (folder / "positions.csv").exists()
    log = read(folder / "polls.csv")
    assert [row["outcome"] for row in log] == ["failed", "failed"]
    assert log[1]["error"] == "TimeoutError: timed out"


def test_collect_polls_every_30_seconds_from_start_until_the_end(
    tmp_path: Path,
) -> None:
    clock_now = [datetime(2026, 12, 25, 5, 59, 0, tzinfo=TORONTO)]
    asked = []

    def sleep(seconds: float) -> None:
        clock_now[0] += timedelta(seconds=seconds)

    def get(url: str) -> bytes:
        asked.append(url)
        clock_now[0] += timedelta(seconds=2)  # each download takes 2 s
        return feed()

    polls = collect(
        tmp_path, clock(6), clock(6, 2), get, now=lambda: clock_now[0], sleep=sleep
    )
    assert polls == 4 and asked == [FEED_URL] * 4
    folder = tmp_path / "ttc-gtfs-realtime" / "2026-12-25"
    log = read(folder / "polls.csv")
    assert [row["poll_time"][11:19] for row in log] == [
        "06:00:00",
        "06:00:30",
        "06:01:00",
        "06:01:30",
    ]
    assert {row["outcome"] for row in log} == {"ok"}
    assert {row["route_vehicles"] for row in log} == {"2"}
    assert len(read(folder / "positions.csv")) == 8


def test_collect_started_again_appends_and_after_the_end_does_nothing(
    tmp_path: Path,
) -> None:
    clock_now = [datetime(2026, 12, 25, 23, 59, 10, tzinfo=TORONTO)]

    def sleep(seconds: float) -> None:
        clock_now[0] += timedelta(seconds=seconds)

    def run() -> int:
        return collect(
            tmp_path, get=lambda url: feed(), now=lambda: clock_now[0], sleep=sleep
        )

    assert run() == 2  # 23:59:10 and 23:59:40: the default end is midnight
    clock_now[0] = datetime(2026, 12, 25, 23, 59, 50, tzinfo=TORONTO)
    assert run() == 1
    stop = clock(23, 59, 50)
    assert collect(tmp_path, until=stop, now=lambda: clock_now[0], sleep=sleep) == 0
    folder = tmp_path / "ttc-gtfs-realtime" / "2026-12-25"
    assert len(read(folder / "polls.csv")) == 3
    assert len(read(folder / "positions.csv")) == 6


def test_the_day_the_clocks_go_back_is_recorded_for_25_hours(tmp_path: Path) -> None:
    clock_now = [datetime(2026, 11, 1, 0, 0, tzinfo=ZoneInfo("America/Toronto"))]

    def sleep(seconds: float) -> None:
        clock_now[0] = clock_now[0].astimezone(UTC) + timedelta(seconds=seconds)

    polls = collect(
        tmp_path, get=lambda url: feed(), now=lambda: clock_now[0], sleep=sleep
    )
    assert polls == 25 * 120
    log = read(tmp_path / "ttc-gtfs-realtime" / "2026-11-01" / "polls.csv")
    assert (log[0]["poll_time"], log[-1]["poll_time"]) == (
        "2026-11-01T00:00:00-04:00",
        "2026-11-01T23:59:30-05:00",
    )
