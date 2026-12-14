"""The raw stage (ADR-0010): which files each source publishes, and where they live.

Raw files are stored exactly as downloaded, at
``<raw_dir>/<source>/<YYYY-MM-DD download date>/<filename>``. Both ``fetch``
(which writes them) and ``build`` (which reads the latest download) use the
definitions here, so the layout is described in one place.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path


class BuildError(RuntimeError):
    """A raw input is missing or doesn't match the layout the build expects."""


@dataclass(frozen=True)
class Resource:
    """One downloadable file in a Toronto Open Data package."""

    filename: str
    resource_id: str


@dataclass(frozen=True)
class Source:
    """A Toronto Open Data package; ``name`` is its CKAN package name.

    ``resource_pattern`` matches resource names that ``fetch`` discovers from
    the package's resource list at runtime, in addition to ``resources``.
    """

    name: str
    resources: tuple[Resource, ...]
    resource_pattern: str | None = None


SIGNALS_CSV = Resource(
    "traffic_signals_4326.csv", "aeda8fd7-e1d6-4d34-b62a-a7d6be10cc96"
)
SIGNALS_README = Resource(
    "traffic_signal_readme.xlsx", "8098ddfa-ec61-4c23-afd7-76830be73e4e"
)
TRAFFIC_SIGNALS = Source("traffic-signals-tabular", (SIGNALS_CSV, SIGNALS_README))

# Centreline segments and intersections are published in two separate packages.
CENTRELINE_CSV = Resource("centreline_4326.csv", "4dec5884-a5cf-49e7-b562-f835150dc0b1")
CENTRELINE = Source("toronto-centreline-tcl", (CENTRELINE_CSV,))
INTERSECTIONS_CSV = Resource(
    "centreline_intersection_4326.csv", "eb42b978-02ad-4528-a033-8bebb9360c57"
)
INTERSECTIONS = Source("intersection-file-city-of-toronto", (INTERSECTIONS_CSV,))

# One raw TMC file per decade; new decades are picked up without code changes.
TMC = Source(
    "traffic-volumes-at-intersections-for-all-modes",
    (),
    resource_pattern=r"tmc_raw_data_\d{4}_\d{4}\.csv",
)

# TTC Routes and Schedules (GTFS); its subway and LRT stops give the station list.
TTC_GTFS_ZIP = Resource(
    "opendata_ttc_schedules.zip", "cfb6b2b8-6191-41e3-bda1-b175c51148cb"
)
TTC_GTFS = Source("ttc-routes-and-schedules", (TTC_GTFS_ZIP,))

SOURCES: tuple[Source, ...] = (
    TRAFFIC_SIGNALS,
    CENTRELINE,
    INTERSECTIONS,
    TMC,
    TTC_GTFS,
)

# Archived by content hash rather than skipped once downloaded, so it isn't in
# SOURCES (ADR-0014). Each check is logged to SIGNAL_TIMING_CHECKS.
TIMING_ZIP = Resource(
    "traffic-signals-timing.zip", "02c90a3a-d754-4023-a283-ed5687e87f1f"
)
SIGNAL_TIMING = Source("traffic-signal-timing", (TIMING_ZIP,))
SIGNAL_TIMING_CHECKS = "checks.csv"


# OpenStreetMap (ADR-0016), outside Toronto Open Data, so not in SOURCES. The
# resource ID is unused: Geofabrik has a fixed URL.
GEOFABRIK_URL = (
    "https://download.geofabrik.de/north-america/canada/ontario/ontario-latest.osm.pbf"
)
ONTARIO_PBF = Resource("ontario-latest.osm.pbf", "")
GEOFABRIK = Source("geofabrik-ontario", (ONTARIO_PBF,))


# Geofabrik's January 1 snapshots of Ontario (ADR-0016 amendment 2), which date
# OSM tags to the year. Published from 2014; a snapshot never changes.
GEOFABRIK_SNAPSHOT_URL = "https://download.geofabrik.de/north-america/canada/ontario/"
FIRST_SNAPSHOT_YEAR = 2014
SNAPSHOTS = Source("geofabrik-ontario-snapshots", ())


def snapshot(year: int) -> Resource:
    """The January 1 snapshot of ``year``: ``ontario-YY0101.osm.pbf``."""
    return Resource(f"ontario-{year % 100:02}0101.osm.pbf", "")


# Environment and Climate Change Canada climate data (#48), through the climate
# site's bulk CSV download: one file per station-month (hourly) or station-year
# (daily). Outside Toronto Open Data, so not in SOURCES.
CLIMATE_URL = "https://climate.weather.gc.ca/climate_data/bulk_data_e.html"
CLIMATE_HOURLY = Source("eccc-climate-hourly", ())
CLIMATE_DAILY = Source("eccc-climate-daily", ())

PEARSON_UNTIL_2013 = 5097  # Toronto Lester B. Pearson Int'l A, climate ID 6158733
PEARSON = 51459  # Toronto Intl A, climate ID 6158731, its successor
TORONTO_CITY = 31688  # Toronto City (Philosopher's Walk), climate ID 6158355


@dataclass(frozen=True)
class ClimateRecord:
    """A station's hourly or daily record, fetched from ``first`` to ``last``
    (year and month; ``None``: to this month)."""

    station_id: int
    hourly: bool
    first: tuple[int, int]
    last: tuple[int, int] | None = None

    @property
    def source(self) -> Source:
        return CLIMATE_HOURLY if self.hourly else CLIMATE_DAILY


# From the first count year, 1984. Pearson's old record ends in mid-June 2013
# and its successor starts that month (ECCC Station Inventory, 2026-12-07);
# Toronto City's hourly precipitation starts in December 2013.
CLIMATE_RECORDS = (
    ClimateRecord(PEARSON_UNTIL_2013, True, (1984, 1), (2013, 7)),
    ClimateRecord(PEARSON, True, (2013, 6)),
    ClimateRecord(TORONTO_CITY, True, (2013, 12)),
    ClimateRecord(PEARSON_UNTIL_2013, False, (1984, 1), (2013, 12)),
    ClimateRecord(PEARSON, False, (2013, 1)),
)


@dataclass(frozen=True)
class ClimatePeriod:
    """One station-month (hourly) or station-year (daily) file."""

    record: ClimateRecord
    year: int
    month: int | None  # None: a daily file, the whole year

    @property
    def resource(self) -> Resource:
        station = self.record.station_id
        if self.month is None:
            return Resource(f"daily_{station}_{self.year}.csv", "")
        return Resource(f"hourly_{station}_{self.year}_{self.month:02}.csv", "")

    @property
    def last_day(self) -> date:
        """The period's last day: a download made after it is complete."""
        if self.month is None or self.month == 12:
            return date(self.year, 12, 31)
        return date(self.year, self.month + 1, 1) - timedelta(days=1)


def climate_periods(record: ClimateRecord, today: date) -> list[ClimatePeriod]:
    """The record's files, from its first period to its last, or to today's."""
    last = record.last or (today.year, today.month)
    if not record.hourly:
        return [
            ClimatePeriod(record, year, None)
            for year in range(record.first[0], last[0] + 1)
        ]
    return [
        ClimatePeriod(record, year, month)
        for year in range(record.first[0], last[0] + 1)
        for month in range(1, 13)
        if record.first <= (year, month) <= last
    ]


@dataclass(frozen=True)
class RawFile:
    """A raw file on disk and the date it was downloaded."""

    path: Path
    source: Source
    download_date: date


def download_folder(raw_dir: Path, source: Source, download_date: date) -> Path:
    return raw_dir / source.name / download_date.isoformat()


def downloads(raw_dir: Path, source: Source, resource: Resource) -> list[RawFile]:
    """Every download of ``resource`` on disk, oldest first."""
    found = []
    source_dir = raw_dir / source.name
    if source_dir.is_dir():
        for folder in source_dir.iterdir():
            try:
                day = date.fromisoformat(folder.name)
            except ValueError:
                continue
            path = folder / resource.filename
            if path.is_file():
                found.append(RawFile(path, source, day))
    return sorted(found, key=lambda raw: raw.download_date)


def latest(raw_dir: Path, source: Source, resource: Resource) -> RawFile:
    """The most recent download of ``resource``, or a BuildError naming it."""
    found = downloads(raw_dir, source, resource)
    if not found:
        expected = raw_dir / source.name / "<YYYY-MM-DD>" / resource.filename
        raise BuildError(
            f"missing raw file for {source.name}: expected {expected}. "
            "Run `traffic-sim fetch` first."
        )
    return found[-1]


def latest_matching(raw_dir: Path, source: Source) -> list[RawFile]:
    """The latest download of each file matching ``source.resource_pattern``."""
    assert source.resource_pattern is not None
    names = {
        path.name
        for path in (raw_dir / source.name).glob("*/*")
        if re.fullmatch(source.resource_pattern, path.name)
    }
    if not names:
        expected = raw_dir / source.name / "<YYYY-MM-DD>"
        raise BuildError(
            f"missing raw files for {source.name}: expected files matching "
            f"{source.resource_pattern} in {expected}. "
            "Run `traffic-sim fetch` first."
        )
    return [latest(raw_dir, source, Resource(name, "")) for name in sorted(names)]
