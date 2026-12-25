"""Hand-made raw midblock counts, in the City's published layouts (#56)."""

import csv
from pathlib import Path

MIDBLOCK_PACKAGE = (
    "traffic-volumes-midblock-vehicle-speed-volume-and-classification-counts"
)
MIDBLOCK_DATE = "2026-12-20"
COMMON = (
    "id,count_id,location_name,longitude,latitude,centreline_id,time_start,"
    "time_end,direction"
).split(",")
# The real speed and class files have 14 and 13 of these; two of each do here.
VOLUMES = {
    "volume": ["volume_15min"],
    "speed": ["vol_1_19kph", "vol_20_25kph"],
    "class": ["vol_fwha1_motorbike", "vol_fwha2_cars"],
}


def midblock_bins(
    count_id: int, segment: str, day: str, hour: int, direction: str,
    volume: int, bins: int = 4,
) -> list[dict]:  # fmt: skip
    """One direction's hour: ``volume`` vehicles in each of ``bins`` bins."""
    return [
        {"count_id": count_id, "centreline_id": segment, "location_name": "Queen St W",
         "time_start": f"{day} {hour:02}:{15 * i:02}:00", "direction": direction,
         "volume": volume}
        for i in range(bins)
    ]  # fmt: skip


def write_midblock(raw_dir: Path, rows: dict[str, list[dict]]) -> None:
    """Write one 2000-2004 file per kind in ``rows``. A speed or class file
    splits each bin's volume over its two columns."""
    folder = raw_dir / MIDBLOCK_PACKAGE / MIDBLOCK_DATE
    folder.mkdir(parents=True, exist_ok=True)
    for kind, bins in rows.items():
        names = VOLUMES[kind]
        path = folder / f"svc_raw_data_{kind}_2000_2004.csv"
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=COMMON + names)
            writer.writeheader()
            for row in bins:
                first = row["volume"] if len(names) == 1 else 1
                split = [first, row["volume"] - first][: len(names)]
                writer.writerow(
                    {k: v for k, v in row.items() if k != "volume"}
                    | dict(zip(names, split, strict=True))
                )
