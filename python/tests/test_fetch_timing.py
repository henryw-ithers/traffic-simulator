"""Fetch archives the Traffic Signal Timing feed by content hash (issue #6).

No network: ``fetch`` takes an injectable HTTP function.
"""

import hashlib
import json
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from osm_fixtures import FakeOhsome, fake_download
from timing_fixtures import TIMING_PACKAGE, TIMING_ZIP
from traffic_sim.fetch import fetch

TODAY = date(2026, 12, 5)
OLD_FEED = b"the feed as of 2026-09-04"
NEW_FEED = b"a refreshed feed"


def fake_get(timing_payload: bytes):
    def get(url: str) -> bytes:
        parsed = urlparse(url)
        query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
        if parsed.path.endswith("/package_show"):
            return json.dumps({"result": {"resources": []}}).encode()
        if parsed.path.endswith("/resource_show"):
            rid = query["id"]
            return json.dumps({"result": {"url": f"https://files/{rid}"}}).encode()
        if parsed.path == "/02c90a3a-d754-4023-a283-ed5687e87f1f":
            return timing_payload
        return b"some other source"

    return get


def snapshot(raw_dir: Path, day: str) -> Path:
    return raw_dir / TIMING_PACKAGE / day / TIMING_ZIP


def write_snapshot(raw_dir: Path, day: str, payload: bytes) -> Path:
    path = snapshot(raw_dir, day)
    path.parent.mkdir(parents=True)
    path.write_bytes(payload)
    return path


def checks(raw_dir: Path) -> list[str]:
    return (raw_dir / TIMING_PACKAGE / "checks.csv").read_text().splitlines()


def sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def test_unchanged_feed_saves_nothing_and_logs_the_check(tmp_path: Path) -> None:
    write_snapshot(tmp_path, "2026-09-04", OLD_FEED)
    fetch(
        tmp_path,
        today=TODAY,
        get=fake_get(OLD_FEED),
        download=fake_download,
        ohsome=FakeOhsome(),
    )
    assert not snapshot(tmp_path, "2026-12-05").exists()
    assert checks(tmp_path) == [
        "checked_on,sha256,result",
        f"2026-12-05,{sha256(OLD_FEED)},unchanged",
    ]


def test_changed_feed_saves_a_new_snapshot(tmp_path: Path) -> None:
    old = write_snapshot(tmp_path, "2026-09-04", OLD_FEED)
    fetch(
        tmp_path,
        today=TODAY,
        get=fake_get(NEW_FEED),
        download=fake_download,
        ohsome=FakeOhsome(),
    )
    assert snapshot(tmp_path, "2026-12-05").read_bytes() == NEW_FEED
    assert old.read_bytes() == OLD_FEED
    assert checks(tmp_path)[-1] == f"2026-12-05,{sha256(NEW_FEED)},saved"


def test_checks_append_to_the_log(tmp_path: Path) -> None:
    fetch(
        tmp_path,
        today=date(2026, 12, 4),
        get=fake_get(OLD_FEED),
        download=fake_download,
        ohsome=FakeOhsome(),
    )
    fetch(
        tmp_path,
        today=TODAY,
        get=fake_get(OLD_FEED),
        download=fake_download,
        ohsome=FakeOhsome(),
    )
    assert checks(tmp_path) == [
        "checked_on,sha256,result",
        f"2026-12-04,{sha256(OLD_FEED)},saved",
        f"2026-12-05,{sha256(OLD_FEED)},unchanged",
    ]


def test_existing_snapshot_for_today_is_never_overwritten(tmp_path: Path) -> None:
    existing = write_snapshot(tmp_path, "2026-12-05", OLD_FEED)
    fetch(
        tmp_path,
        today=TODAY,
        force=True,
        get=fake_get(NEW_FEED),
        download=fake_download,
        ohsome=FakeOhsome(),
    )
    assert existing.read_bytes() == OLD_FEED
    assert checks(tmp_path)[-1] == f"2026-12-05,{sha256(NEW_FEED)},kept_existing"
