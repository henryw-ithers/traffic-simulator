"""The raw stage (ADR-0010): which files each source publishes, and where they live.

Raw files are stored exactly as downloaded, at
``<raw_dir>/<source>/<YYYY-MM-DD download date>/<filename>``. Both ``fetch``
(which writes them) and ``build`` (which reads the latest download) use the
definitions here, so the layout is described in one place.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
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
    """A Toronto Open Data package; ``name`` is its CKAN package name."""

    name: str
    resources: tuple[Resource, ...]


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

SOURCES: tuple[Source, ...] = (TRAFFIC_SIGNALS, CENTRELINE, INTERSECTIONS)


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
