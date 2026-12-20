"""Fetch finds TMC decade files from the package's resource list (issue #4).

No network: ``fetch`` takes an injectable HTTP function.
"""

import json
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from midblock_fixtures import MIDBLOCK_PACKAGE
from osm_fixtures import fake_download
from tmc_fixtures import TMC_PACKAGE
from traffic_sim.fetch import fetch
from weather_fixtures import CLIMATE_CSV

# Names as Toronto Open Data lists them: file resources end in .csv/.xml/.json, the
# datastore copies of the same tables have no extension.
TMC_RESOURCES = [
    ("tmc_raw_data_1980_1989", "CSV", "ds-1980"),
    ("tmc_raw_data_1980_1989.csv", "CSV", "rid-1980"),
    ("tmc_raw_data_1980_1989.json", "JSON", "rid-1980-json"),
    ("tmc_summary_data.csv", "CSV", "rid-summary"),
    # A decade the code has never heard of.
    ("tmc_raw_data_2030_2039.csv", "CSV", "rid-2030"),
]

# The midblock counts' raw files (#56) are listed without an extension.
MIDBLOCK_RESOURCES = [
    ("svc_raw_data_volume_2005_2009", "CSV", "rid-volume"),
    ("svc_raw_data_speed_2025_2029", "CSV", "rid-speed"),
    ("svc_raw_data_class_2000_2004", "CSV", "rid-class"),
    ("svc_summary_data", "CSV", "ds-svc-summary"),
    ("svc_summary_data.csv", "CSV", "rid-svc-summary"),
]


def fake_get(url: str) -> bytes:
    parsed = urlparse(url)
    query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
    if parsed.path.endswith("/package_show"):
        listed = {TMC_PACKAGE: TMC_RESOURCES, MIDBLOCK_PACKAGE: MIDBLOCK_RESOURCES}
        resources = [
            {"name": name, "format": fmt, "id": rid}
            for name, fmt, rid in listed[query["id"]]
        ]
        return json.dumps({"result": {"resources": resources}}).encode()
    if parsed.path.endswith("/resource_show"):
        rid = query["id"]
        return json.dumps({"result": {"url": f"https://files/{rid}"}}).encode()
    if parsed.netloc == "climate.weather.gc.ca":
        return CLIMATE_CSV
    return f"contents of {parsed.path}".encode()


def test_fetch_downloads_every_decade_file_in_the_resource_list(
    tmp_path: Path,
) -> None:
    fetch(
        tmp_path,
        today=date(2026, 12, 4),
        get=fake_get,
        download=fake_download,
    )
    folder = tmp_path / TMC_PACKAGE / "2026-12-04"
    assert sorted(path.name for path in folder.iterdir()) == [
        "tmc_raw_data_1980_1989.csv",
        "tmc_raw_data_2030_2039.csv",
    ]
    assert (folder / "tmc_raw_data_2030_2039.csv").read_bytes() == (
        b"contents of /rid-2030"
    )
    midblock = tmp_path / MIDBLOCK_PACKAGE / "2026-12-04"
    assert sorted(path.name for path in midblock.iterdir()) == [
        "svc_raw_data_class_2000_2004.csv",
        "svc_raw_data_speed_2025_2029.csv",
        "svc_raw_data_volume_2005_2009.csv",
    ]
