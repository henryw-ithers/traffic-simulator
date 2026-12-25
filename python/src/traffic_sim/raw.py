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

# 3D Massing (issue #44): one building-footprint shapefile per year, 2016 to
# 2025; the City published none for 2024. 2026's isn't fetched: it was
# published after the latest count, 2026-11-24. Nor are the package's
# Multipatch zips (3D solids of the same buildings).
MASSING_RESOURCE_IDS = {
    2016: "18cd7933-a44a-454b-92f1-73384661b61b",
    2017: "2edb15fb-5f8a-4e70-b71b-57e11402dd1b",
    2018: "97abd447-3119-4ded-a8d1-605e49f9efcd",
    2019: "240bc13d-9e15-4e2a-95b4-73c3e45c0d19",
    2020: "9166d5e7-0a94-4b32-99b4-221c53891ce7",
    2021: "cfb74289-d120-4de9-bb9e-0a725a6fdfff",
    2022: "e6e0596e-8cb5-4ec4-b543-22ba21acbc07",
    2023: "246c8ae2-3d5a-40e4-a8c0-9d597725cf70",
    2025: "667237d6-4d3c-4cf3-8cb7-e91c48d59375",
}
MASSING_PUBLISHED = {
    2016: date(2016, 11, 15),
    2017: date(2017, 11, 15),
    2018: date(2018, 11, 14),
    2019: date(2019, 11, 7),
    2020: date(2020, 11, 20),
    2021: date(2021, 11, 15),
    2022: date(2022, 11, 30),
    2023: date(2023, 12, 8),
    2025: date(2025, 12, 2),
}
"""The day each snapshot was published: its CKAN resource's ``last_modified``,
read 2026-12-18. None is before its shapefile's own date, and only 2019's is
after it (2019-11-05). The resources' ``created`` dates, all 2026-04-13, are a
re-upload's. See docs/data-sources.md."""


def massing_shapefile(year: int) -> Resource:
    """The 3D Massing shapefile of ``year``, as the City names it."""
    return Resource(f"3DMassingShapefile_{year}_WGS84.zip", MASSING_RESOURCE_IDS[year])


MASSING = Source(
    "3d-massing", tuple(massing_shapefile(year) for year in MASSING_RESOURCE_IDS)
)
# The City's bikeways today, with install and upgrade years (issue #47).
CYCLING_NETWORK_CSV = Resource(
    "cycling-network-4326.csv", "264ec41d-7a88-4953-9675-0bfc7a527496"
)
CYCLING_NETWORK = Source("cycling-network", (CYCLING_NETWORK_CSV,))
# Counts between intersections (issue #56), in 15-minute bins: one file per
# kind of count (volume, speed, vehicle class) and five years.
MIDBLOCK = Source(
    "traffic-volumes-midblock-vehicle-speed-volume-and-classification-counts",
    (),
    resource_pattern=r"svc_raw_data_(volume|speed|class)_\d{4}_\d{4}(\.csv)?",
)

SOURCES: tuple[Source, ...] = (
    TRAFFIC_SIGNALS,
    CENTRELINE,
    INTERSECTIONS,
    TMC,
    TTC_GTFS,
    MASSING,
    CYCLING_NETWORK,
    MIDBLOCK,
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


# Statistics Canada's census (issue #45), outside Toronto Open Data, so not in
# SOURCES. Each census has a Geographic Attribute File (population and land
# area by dissemination block) and a dissemination block digital boundary file
# (ArcGIS shapefile), both under the Statistics Canada Open Licence. The
# resource IDs are unused: each file has a fixed URL.
STATCAN_CENSUS = Source("statcan-census", ())
STATCAN = "https://www12.statcan.gc.ca/census-recensement/"


@dataclass(frozen=True)
class Census:
    """One census: its year, census day, and its two raw files and their URLs."""

    year: int
    census_day: date
    attributes: Resource
    attributes_url: str
    boundaries: Resource
    boundaries_url: str


def _census(year: int, day: date, attributes_url: str, boundaries_url: str) -> Census:
    return Census(
        year,
        day,
        Resource(attributes_url.rsplit("/", 1)[1], ""),
        attributes_url,
        Resource(boundaries_url.rsplit("/", 1)[1], ""),
        boundaries_url,
    )


CENSUSES: tuple[Census, ...] = (
    # 2011's attribute file comes as fixed-width text or Excel; Excel has a header.
    _census(
        2011,
        date(2011, 5, 10),
        STATCAN + "2011/geo/ref/files-fichiers/2011_92-151_XBB_xlsx.zip",
        STATCAN + "2011/geo/bound-limit/files-fichiers/gdb_000a11a_e.zip",
    ),
    _census(
        2016,
        date(2016, 5, 10),
        STATCAN + "2016/geo/ref/gaf/files-fichiers/2016_92-151_XBB_csv.zip",
        STATCAN + "2011/geo/bound-limit/files-fichiers/2016/ldb_000a16a_e.zip",
    ),
    _census(
        2021,
        date(2021, 5, 11),
        STATCAN + "2021/geo/aip-pia/attribute-attribs/files-fichiers/2021_92-151_X.zip",
        STATCAN + "2021/geo/sip-pis/boundary-limites/files-fichiers/ldb_000a21a_e.zip",
    ),
)
"""Census day is the census's reference date; a count uses the latest census
taken on or before its date."""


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
