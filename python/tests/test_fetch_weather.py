"""Fetch downloads Environment and Climate Change Canada climate data (#48).

Hourly data for Pearson (stations 5097, then 51459) and Toronto City (31688),
one CSV per station-month, and Pearson's daily data, one CSV per station-year,
through the climate site's bulk download. No network: ``fetch`` takes an
injectable HTTP function.
"""

from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from osm_fixtures import fake_download
from osm_fixtures import fake_get as ckan_get
from traffic_sim.fetch import fetch
from traffic_sim.raw import BuildError
from weather_fixtures import CLIMATE_CSV

TODAY = date(2026, 12, 14)
HOURLY = "eccc-climate-hourly"
DAILY = "eccc-climate-daily"
DOCS = Path(__file__).resolve().parents[2] / "docs" / "data-sources.md"


class Recorder:
    """Answers the climate site with its query string; anything else as CKAN."""

    def __init__(self) -> None:
        self.climate: list[dict[str, str]] = []

    def __call__(self, url: str) -> bytes:
        parsed = urlparse(url)
        if parsed.netloc != "climate.weather.gc.ca":
            return ckan_get(url)
        assert parsed.path == "/climate_data/bulk_data_e.html"
        query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
        self.climate.append(query)
        # A CSV header line, then the query, so tests can see what was asked.
        return CLIMATE_CSV + parsed.query.encode()


def run_fetch(raw_dir: Path, today: date = TODAY, force: bool = False) -> Recorder:
    get = Recorder()
    fetch(raw_dir, force=force, today=today, get=get, download=fake_download)
    return get


def names(raw_dir: Path, source: str, day: date = TODAY) -> list[str]:
    return sorted(path.name for path in (raw_dir / source / day.isoformat()).iterdir())


def test_fetch_saves_each_station_month_and_station_year(tmp_path: Path) -> None:
    run_fetch(tmp_path)
    hourly = names(tmp_path, HOURLY)
    # Pearson's old record from the first count year to its July 2013 end, its
    # successor from June 2013, Toronto City from December 2013 (its rain
    # starts then), each through this month.
    pearson_old = [f"hourly_5097_{y}_{m:02}.csv" for y in range(1984, 2014)
                   for m in range(1, 13) if (y, m) <= (2013, 7)]  # fmt: skip
    pearson = [f"hourly_51459_{y}_{m:02}.csv" for y in range(2013, 2027)
               for m in range(1, 13) if (2013, 6) <= (y, m)]  # fmt: skip
    city = [f"hourly_31688_{y}_{m:02}.csv" for y in range(2013, 2027)
            for m in range(1, 13) if (2013, 12) <= (y, m)]  # fmt: skip
    assert hourly == sorted(pearson_old + pearson + city)
    daily = names(tmp_path, DAILY)
    assert daily == sorted(
        [f"daily_5097_{y}.csv" for y in range(1984, 2014)]
        + [f"daily_51459_{y}.csv" for y in range(2013, 2027)]
    )
    # Saved as downloaded, from the bulk CSV for that station and period.
    saved = (
        (tmp_path / HOURLY / "2026-12-14" / "hourly_51459_2018_01.csv")
        .read_text(encoding="utf-8-sig")
        .splitlines()[1]
    )
    query = {k: v[0] for k, v in parse_qs(saved).items()}
    assert query == {"format": "csv", "stationID": "51459", "Year": "2018",
                     "Month": "1", "Day": "1", "timeframe": "1"}  # fmt: skip
    saved = (
        (tmp_path / DAILY / "2026-12-14" / "daily_5097_1990.csv")
        .read_text(encoding="utf-8-sig")
        .splitlines()[1]
    )
    query = {k: v[0] for k, v in parse_qs(saved).items()}
    assert query["stationID"] == "5097" and query["Year"] == "1990"
    assert query["timeframe"] == "2"


def test_a_downloaded_period_is_skipped_unless_forced(tmp_path: Path) -> None:
    run_fetch(tmp_path)
    later = date(2026, 12, 20)
    get = run_fetch(tmp_path, today=later)
    # Only the periods that hadn't ended when they were downloaded come again:
    # this month and this year.
    assert sorted((q["stationID"], q["timeframe"]) for q in get.climate) == [
        ("31688", "1"), ("51459", "1"), ("51459", "2")
    ]  # fmt: skip
    assert names(tmp_path, HOURLY, later) == [
        "hourly_31688_2026_12.csv", "hourly_51459_2026_12.csv"
    ]  # fmt: skip
    assert names(tmp_path, DAILY, later) == ["daily_51459_2026.csv"]
    # Next month, December is complete and fetched once more, then never again.
    january = date(2027, 1, 2)
    run_fetch(tmp_path, today=january)
    assert "hourly_51459_2026_12.csv" in names(tmp_path, HOURLY, january)
    get = run_fetch(tmp_path, today=date(2027, 1, 3))
    assert {q["Year"] for q in get.climate} == {"2027"}
    # Forced: everything again.
    forced = date(2027, 1, 4)
    get = run_fetch(tmp_path, today=forced, force=True)
    hourly, daily = names(tmp_path, HOURLY, forced), names(tmp_path, DAILY, forced)
    assert "hourly_5097_1984_01.csv" in hourly and "daily_5097_1984.csv" in daily
    assert len(get.climate) == len(hourly) + len(daily)
    assert len(hourly) == 355 + 164 + 158  # to January 2027


def test_a_web_page_instead_of_a_csv_fails_and_saves_nothing(tmp_path: Path) -> None:
    # The climate site answers some clients with its HTML page, status 200.
    def get(url: str) -> bytes:
        if urlparse(url).netloc == "climate.weather.gc.ca":
            return b'<!DOCTYPE html>\r\n<html class="no-js" lang="en">'
        return ckan_get(url)

    with pytest.raises(BuildError, match="not a climate CSV"):
        fetch(tmp_path, today=TODAY, get=get, download=fake_download)
    assert not (tmp_path / HOURLY).exists()


def test_licence_and_attribution_are_recorded() -> None:
    docs = DOCS.read_text(encoding="utf-8")
    row = next(line for line in docs.splitlines() if "Environment and Climate" in line
               and line.startswith("|"))  # fmt: skip
    assert "Open Government Licence – Canada" in row
    assert "https://open.canada.ca/en/open-government-licence-canada" in row
    assert "Environment and Climate Change Canada" in row
    assert "eccc-climate-hourly" in docs and "eccc-climate-daily" in docs
