"""A hand-made raw Cycling Network CSV, in the City's published layout (#47)."""

import csv
import json
from pathlib import Path

CYCLING_PACKAGE = "cycling-network"
CYCLING_CSV = "cycling-network-4326.csv"
CYCLING_DATE = "2026-12-14"

HEADER = (
    "_id,SEGMENT_ID,INSTALLED,UPGRADED,PRE_AMALGAMATION,STREET_NAME,FROM_STREET,"
    "TO_STREET,ROADCLASS,CNPCLASS,SURFACE,OWNER,DIR_LOWORDER,INFRA_LOWORDER,"
    "INFRA_HIGHORDER,CONVERTED,geometry"
).split(",")


def bikeway_row(
    segment_id: str,
    street: str,
    installed: str,
    infra_high: str,
    coordinates: list[list[float]],
    upgraded: str = "",
    converted: str = " ",
    infra_low: str = " ",
) -> dict[str, str]:
    """One bikeway. Blank text fields are a space, as the City publishes them;
    a blank ``UPGRADED`` is empty."""
    row = {column: " " for column in HEADER}
    row.update(
        {
            "_id": segment_id,
            "SEGMENT_ID": segment_id,
            "INSTALLED": installed,
            "UPGRADED": upgraded,
            "STREET_NAME": street,
            "INFRA_LOWORDER": infra_low,
            "INFRA_HIGHORDER": infra_high,
            "CONVERTED": converted,
            "geometry": json.dumps(
                {"coordinates": [coordinates], "type": "MultiLineString"}
            ),
        }
    )
    return row


def write_cycling_network(raw_dir: Path, rows: list[dict[str, str]]) -> Path:
    folder = raw_dir / CYCLING_PACKAGE / CYCLING_DATE
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / CYCLING_CSV
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=HEADER)
        writer.writeheader()
        writer.writerows(rows)
    return path
