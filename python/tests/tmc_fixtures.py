"""Hand-made TMC raw files in the City's published decade-file layout.

Shared by the TMC build tests and by other build tests, since ``build`` needs
every source's raw files to be present.
"""

from __future__ import annotations

import csv
from pathlib import Path

TMC_PACKAGE = "traffic-volumes-at-intersections-for-all-modes"

MOVEMENT_COLUMNS = [
    f"{approach}_appr_{mode}_{turn}"
    for mode in ("cars", "truck", "bus")
    for approach in "nsew"
    for turn in "rtl"
]
TMC_HEADER = (
    "_id,count_id,count_date,location_name,longitude,latitude,centreline_type,"
    "centreline_id,px,start_time,end_time"
).split(",") + (
    MOVEMENT_COLUMNS
    + [f"{approach}_appr_peds" for approach in "nsew"]
    + [f"{approach}_appr_bike" for approach in "nsew"]
)

BAY_DUNDAS = {
    "count_id": "3",
    "count_date": "1984-01-03",
    "location_name": "Bay St / Dundas St W",
    "longitude": "-79.3837661930223",
    "latitude": "43.6557159692698",
    "centreline_type": "2",
    "centreline_id": "13465822",
    "px": "66",
}
CUMMER_FLEMING = {
    "count_id": "39555",
    "count_date": "2020-02-11",
    "location_name": "Cummer Ave / Fleming Dr",
    "longitude": "-79.3858861806395",
    "latitude": "43.7940780066153",
    "centreline_type": "2",
    "centreline_id": "13444290",
    "px": "",
}


def tmc_row(count: dict[str, str], start: str, end: str, **volumes: int) -> dict:
    """One wide 15-minute row; volumes not named are 0, as the City publishes."""
    row = {column: "0" for column in TMC_HEADER}
    day = count["count_date"]
    row.update(count, start_time=f"{day}T{start}:00", end_time=f"{day}T{end}:00")
    row.update({column: str(volume) for column, volume in volumes.items()})
    return row


# Bay / Dundas (inside the fixture Study Area), an 8-hour count with a gap at
# 07:00: 07:00 has two counted bins, 08:00 has all four.
TMC_1980S = [
    tmc_row(
        BAY_DUNDAS, "07:30", "07:45", n_appr_cars_t=73, s_appr_truck_l=2, e_appr_peds=28
    ),
    tmc_row(BAY_DUNDAS, "07:45", "08:00", n_appr_cars_t=80, n_appr_bus_t=3),
    tmc_row(BAY_DUNDAS, "08:00", "08:15", n_appr_cars_t=90, w_appr_cars_r=5),
    tmc_row(BAY_DUNDAS, "08:15", "08:30", n_appr_cars_t=60),
    tmc_row(BAY_DUNDAS, "08:30", "08:45", n_appr_cars_t=70, e_appr_peds=10),
    tmc_row(BAY_DUNDAS, "08:45", "09:00", n_appr_cars_t=50),
]
# Cummer / Fleming (outside the fixture Study Area), two bins at 16:00.
TMC_2020S = [
    tmc_row(
        CUMMER_FLEMING,
        "16:00",
        "16:15",
        e_appr_cars_t=85,
        e_appr_bike=4,
        s_appr_truck_r=1,
    ),
    tmc_row(CUMMER_FLEMING, "16:15", "16:30", e_appr_cars_t=95),
]

TMC_1980S_DOWNLOAD = "2026-11-20"
TMC_2020S_DOWNLOAD = "2026-11-21"


def write_tmc(
    raw_dir: Path,
    filename: str,
    download_date: str,
    rows: list[dict],
    header: list[str] = TMC_HEADER,
) -> Path:
    folder = raw_dir / TMC_PACKAGE / download_date
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def write_tmc_fixture(raw_dir: Path, header: list[str] = TMC_HEADER) -> None:
    """Two decade files, downloaded on different dates."""
    write_tmc(
        raw_dir, "tmc_raw_data_1980_1989.csv", TMC_1980S_DOWNLOAD, TMC_1980S, header
    )
    write_tmc(
        raw_dir, "tmc_raw_data_2020_2029.csv", TMC_2020S_DOWNLOAD, TMC_2020S, header
    )
