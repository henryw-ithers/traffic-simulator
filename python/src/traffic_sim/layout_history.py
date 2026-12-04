"""The layout history file (ADR-0013): Construction Periods and layout changes.

One hand-maintained YAML list of events, each listing the Centreline
intersections it affected. ``load_layout_history`` validates everything that
can be checked without the Centreline; ``build`` checks the IDs.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, ValidationError

from traffic_sim.raw import BuildError


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: HttpUrl
    accessed: date


class LayoutEvent(BaseModel):
    """A Construction Period (``construction``) or a permanent ``layout_change``
    that starts a new Layout Period. An empty ``end`` means ongoing."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    kind: Literal["construction", "layout_change"]
    centreline_intersection_ids: list[int] = Field(min_length=1)
    start: date
    end: date | None = None
    description: str = Field(min_length=1)
    sources: list[Citation] = Field(min_length=1)


def load_layout_history(path: Path) -> list[LayoutEvent]:
    """Read and validate the layout history file; raise BuildError if invalid."""
    if not path.is_file():
        raise BuildError(f"missing layout history file: {path}")
    rows = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if not isinstance(rows, list):
        raise BuildError(f"{path}: expected a YAML list of events")
    events = []
    for number, row in enumerate(rows, start=1):
        label = row.get("id", f"event {number}") if isinstance(row, dict) else number
        try:
            event = LayoutEvent.model_validate(row)
        except ValidationError as error:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()
            )
            raise BuildError(f"{path}: invalid event {label}: {problems}") from error
        if event.end is not None and event.end < event.start:
            raise BuildError(
                f"{path}: event {event.id} has end {event.end} before start "
                f"{event.start}"
            )
        events.append(event)
    repeated = [i for i, n in Counter(e.id for e in events).items() if n > 1]
    if repeated:
        raise BuildError(f"{path}: repeated event id(s) {', '.join(repeated)}")
    return events
