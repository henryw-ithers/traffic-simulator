"""Hand-made Traffic Signal Timing snapshots in the City's published layout.

Shared by the timing build tests and by other build tests, since ``build``
needs every source's raw files to be present.
"""

from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path

TIMING_PACKAGE = "traffic-signal-timing"
TIMING_ZIP = "traffic-signals-timing.zip"

TIMING_HEADER = (
    "TCS,PHASE,LAST_UPDATED,PHASE_STATUS,PHASE_PED_STATUS,PHASE_HOLD,PHASE_CALL,"
    "PHASE_OMIT,PHASE_PED_CALL,PHASE_PED_OMIT,PHASE_STATUS_TEXT,"
    "PHASE_PED_STATUS_TEXT,PHASE_CALL_TEXT"
).split(",")


def timing_row(tcs: str, phase: str, last_updated: str, status_text: str) -> dict:
    row = {column: "" for column in TIMING_HEADER}
    row.update(
        {
            "TCS": tcs,
            "PHASE": phase,
            "LAST_UPDATED": last_updated,
            "PHASE_STATUS": "10",
            "PHASE_CALL": "2",
            "PHASE_STATUS_TEXT": status_text,
            "PHASE_CALL_TEXT": "Dropped",
        }
    )
    return row


# Real rows are 2024 events in a file the City last refreshed in 2026.
FIXTURE_TIMING = [
    timing_row("137", "6", "2024-06-20T13:13:59Z", "End Yellow Clearance"),
    # 02:30 UTC on the 21st is still the 20th in Toronto.
    timing_row("26", "5", "2024-06-21T02:30:00Z", "Green Termination"),
]


def timing_zip(
    rows: list[dict] = FIXTURE_TIMING, header: list[str] = TIMING_HEADER
) -> bytes:
    """A ZIP holding one CSV, as Toronto Open Data publishes it."""
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=header, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        archive.writestr("traffic-signals-timing.csv", text.getvalue())
    return payload.getvalue()


def write_timing_fixture(
    raw_dir: Path, snapshot_date: str = "2026-09-04", payload: bytes | None = None
) -> Path:
    folder = raw_dir / TIMING_PACKAGE / snapshot_date
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / TIMING_ZIP
    path.write_bytes(timing_zip() if payload is None else payload)
    return path
