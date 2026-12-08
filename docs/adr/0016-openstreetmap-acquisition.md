# ADR-0016: OpenStreetMap from dated Geofabrik extracts, with history from ohsome

**Status:** Accepted (Henry, 2026-12-08)
**Date:** 2026-12-08
**Deciders:** Henry
**Builds on:** [ADR-0009](0009-simulator-sumo.md) (OpenStreetMap as the lane source), [ADR-0010](0010-data-platform.md) (raw, staged and marts stages; provenance)

## Context

Milestone 2 part 2 ([#25](https://github.com/henryw-ithers/traffic-simulator/issues/25)) adds Volume Model features from OpenStreetMap: lanes and turn lanes, parking, speed limits, one-way tags and turn restrictions. ADR-0009 and ADR-0010 already accept OpenStreetMap as a source; neither says how it is downloaded.

Two things are needed:

1. **Today's map** for the Study Area, as a file that can be rebuilt later. ADR-0010 requires every derived table to record its source datasets and download dates.
2. **Tag history**, so that turn restrictions and one-way tags can be dated (point-in-time features). Henry asked for this because many restrictions changed in recent years. The date a tag first appears in OpenStreetMap is when it was mapped, an upper bound on when it took effect.

The old corridor scripts used the Overpass API through osmnx. Overpass answers live queries with no saved snapshot, and it timed out repeatedly during the trip-generator research (2026-12-07).

## Decision

1. **Today's map:** `fetch` downloads Geofabrik's daily Ontario extract (`.osm.pbf`, about 1 GB) into the raw stage, with its download date and Geofabrik's file timestamp recorded. Existing files are skipped unless forced, like the City data.
2. **Reading it:** pyosmium (new dependency, added with uv) reads the extract and clips it to the Study Area plus a buffer. Staged tables hold the ways, tags and turn-restriction relations needed, joined to Centreline segments and intersections, with provenance.
3. **History:** the ohsome API (HeiGIT, Heidelberg University; free, no key) answers when each turn restriction and one-way tag first appeared and when it changed. Each query and its response are stored in the raw stage with the query date, so staged tables rebuild without re-querying.
4. **Licence:** OpenStreetMap data is ODbL; the README already credits it. Derived data stays in the gitignored data folder. Whether published prediction tables count as an ODbL Produced Work is decided when something OpenStreetMap-derived is first published.

## Options considered

| Option | Assessment |
|---|---|
| Geofabrik extract + pyosmium, ohsome for history (chosen) | Dated, rebuildable snapshot like every other source; history from a service built for it. Costs one dependency and one external service. |
| Overpass API + ohsome | No new dependency, but no saved snapshot, a different answer each day, and repeated timeouts in practice. |
| Geofabrik extract + pyosmium, no history | Simplest, but drops Henry's requirement to date turn restrictions. |

## Consequences

- `fetch` gains a large download; CI doesn't run `fetch`, and tests use small saved sample files.
- The OpenStreetMap corridor scripts (old bounding box) are superseded for features; they stay for the SUMO network work until milestone 3 decides otherwise.
- ohsome is an external dependency at fetch time; if it is unavailable, history features can't be refreshed, but stored responses still rebuild.
- data-sources.md gains Geofabrik and ohsome entries with licences.

## Action items

1. [x] Henry: accept or amend this ADR. Accepted 2026-12-08.
2. [ ] Implement the download, staging and coverage report (part 2a ticket 1).
