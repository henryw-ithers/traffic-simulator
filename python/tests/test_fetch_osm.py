"""Fetch downloads OpenStreetMap: the Geofabrik extract and ohsome history (#26).

No network: ``fetch`` takes injectable HTTP functions.
"""

import json
from datetime import date
from pathlib import Path

from osm_fixtures import FakeOhsome, fake_download, fake_get
from traffic_sim.fetch import MissingApiKey, fetch

TODAY = date(2026, 12, 8)


def run_fetch(raw_dir: Path, ohsome: FakeOhsome, force: bool = False) -> None:
    fetch(
        raw_dir,
        force=force,
        today=TODAY,
        get=fake_get,
        download=fake_download,
        ohsome=ohsome,
    )


def test_fetch_saves_the_extract_and_each_ohsome_query_with_its_response(
    tmp_path: Path,
) -> None:
    ohsome = FakeOhsome()
    run_fetch(tmp_path, ohsome)
    extract = tmp_path / "geofabrik-ontario" / "2026-12-08" / "ontario-latest.osm.pbf"
    assert extract.read_bytes() == (
        b"https://download.geofabrik.de/north-america/canada/ontario/"
        b"ontario-latest.osm.pbf"
    )
    folder = tmp_path / "ohsome" / "2026-12-08"
    for name in ("turn_restrictions", "oneway"):
        assert (folder / f"{name}.parquet").read_bytes() == f"rows for {name}".encode()
        query = json.loads((folder / f"{name}.query.json").read_text())
        assert query["queried_on"] == "2026-12-08"
        # The latest data ohsome holds, from its metadata, ends the time range.
        assert query["body"]["time"] == {
            "start": "2007-10-08T00:00:00Z",
            "end": "2026-12-07T21:00:00Z",
        }
        # The default Study Area's bounding box, 0.01 degrees wider each way.
        aoi = [round(value, 4) for value in query["body"]["aoi"]]
        assert aoi == [-79.5496, 43.6093, -79.3141, 43.7789]
    filters = [body["filter"] for _, body in ohsome.posts]
    assert filters == [
        "type:relation and type=restriction",
        "type:way and highway=* and oneway=*",
    ]


def test_fetch_skips_files_already_downloaded_unless_forced(tmp_path: Path) -> None:
    run_fetch(tmp_path, FakeOhsome())
    later = FakeOhsome()
    run_fetch(tmp_path, later)
    assert later.posts == []
    run_fetch(tmp_path, later, force=True)
    assert len(later.posts) == 2


def test_fetch_without_an_ohsome_key_still_downloads_the_rest(tmp_path: Path) -> None:
    def no_key(path: str, body: dict | None) -> bytes:
        raise MissingApiKey("OHSOME_API_KEY is not set")

    run_fetch(tmp_path, no_key)
    assert (tmp_path / "geofabrik-ontario" / "2026-12-08").is_dir()
    assert not (tmp_path / "ohsome").exists()
