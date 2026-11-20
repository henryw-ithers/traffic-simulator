# ADR-0013: Layout history file format

**Status:** Accepted (Henry, 2026-11-20)
**Date:** 2026-11-20
**Deciders:** Henry

## Context

The Volume Model trains on the full TMC history, but many intersections changed over that time. Eglinton Ave was under Crosstown construction for years, and streetscape and bike-lane projects removed traffic lanes elsewhere. A count is only useful as training data, or as evidence for a Simulation Area, when we know whether it was taken under the current layout. Toronto Open Data has no complete record of these changes, so most of the history has to be entered by hand and cited. [ADR-0010](0010-data-platform.md) says the pipeline's boundaries and reference data live in data files, not in code. This ADR sets the format of that file.

## Decision

### 1. One YAML file of events

The layout history is a single YAML file in the repo, validated by a pydantic model. Each event has:

| Field | Meaning |
|---|---|
| `id` | Short unique slug for the event. |
| `kind` | `construction` (a Construction Period) or `layout_change` (starts a new Layout Period). |
| `centreline_intersection_ids` | List of Centreline intersection IDs the event affected. |
| `start` | Date the event began. |
| `end` | Date it ended. Optional: an empty end means ongoing. A `layout_change` normally has only a `start`. |
| `description` | One or two plain sentences. |
| `sources` | List of `{url, accessed}` pairs. At least one is required. |

One event can list many intersections, so a corridor-long project like the Crosstown is one entry, not hundreds of rows.

### 2. What counts as a layout change

A layout change is a permanent change to lanes, turn prohibitions or intersection geometry. Signal phasing changes are recorded when a source turns up, but nobody searches for them, because they are rarely published.

### 3. Validation fails the build

`build` stops with a clear message if an ID isn't in the staged Centreline, if `end` comes before `start`, if an `id` repeats, or if an event has no source.

### 4. Hand entries win

If a Toronto Open Data source is staged as a seed, its events are merged in, and hand-entered events take precedence where they disagree.

### 5. Unknown history stays unknown

Counts at intersections with no events get `layout_history_known = false` and `current_layout = null`. They are never assumed unchanged.

## Options considered

| Option | Assessment |
|---|---|
| CSV, one row per event per intersection | Easy to load, but corridor events repeat across hundreds of rows, and diffs are hard to review. |
| YAML events listing intersections (chosen) | One readable entry per real-world event. pydantic validates it. Reviews well in a diff. |
| GeoJSON event polygons | Captures corridor extents, but polygons are hard to review by eye and can catch the wrong intersections at their edges. |

## Consequences

- Turning volumes gain four tags: Layout Period, `during_construction`, `current_layout` and `layout_history_known`.
- Simulation Area screening treats unknown history as flagged (`layout_assumed`), not as a failure. Milestone 3 confirms those layouts against current imagery.
- The file needs maintenance as new projects finish. Its coverage limits go in the milestone 1 write-up.

## Action items

1. [x] Henry: review and accept or amend this ADR. Accepted 2026-11-20.
2. [ ] Write the pydantic model and the validation in `build` (issue #7).
3. [ ] Enter the Eglinton Crosstown events in the Study Area, with sources (issue #7).
