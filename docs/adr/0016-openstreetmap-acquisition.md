# ADR-0016: OpenStreetMap from dated Geofabrik extracts, with history from yearly Geofabrik snapshots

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

## Amendment 1: history from a Geofabrik full-history extract, not ohsome

**Status:** Accepted (Henry, 2026-12-08). Superseded by Amendment 2.

**Context.** The ohsome API's v1, which needed no key, shut down on 2026-11-30. v2 refuses requests without an API key (found while building #26). Decision 3 can't be carried out as written.

**Decision.** Decision 3 is replaced:

3. **History:** Geofabrik's full-history Ontario extract (`ontario-internal.osh.pbf`, from its internal server, which needs an OpenStreetMap account login) holds every version of every object, with timestamps. Henry downloads it by hand, because the login is his, into `data/raw/geofabrik-ontario-history/<download date>/`. `build` reads it with pyosmium, already a dependency, clipped like the current extract, and stages when each turn restriction and one-way tag first appeared and when it last changed. The ohsome code from #26 is removed.

**Consequences.**
- No third-party API at fetch time. `fetch` doesn't download the history file; `build` reads the latest one on disk and skips the history tables, with a message, if there is none.
- Internal extracts carry contributor user names and IDs, which are personal data under Geofabrik's terms. They stay in the gitignored data folder; staged tables keep only object IDs, versions, timestamps and tags, never user fields.
- The file is several times the size of the current extract. Only the Study Area plus buffer is kept after staging.
- Options considered: an ohsome key (needs registration with HeiGIT, whose terms weren't checked) and dropping history (loses Henry's requirement). Henry chose this option.

**Action items.**
1. [x] Henry: accept this amendment. Accepted 2026-12-08.
2. [ ] Henry: log in at osm-internal.download.geofabrik.de with an OpenStreetMap account and download the Ontario `.osh.pbf`.
3. [ ] #30: replace the ohsome fetch and staging with the history-file reader; update data-sources.md.

## Amendment 2: history from Geofabrik's yearly public snapshots

**Status:** Accepted (Henry, 2026-12-09). Henry chose this option on 2026-12-08 after the full-history download didn't work for him. It replaces Amendment 1's decision.

**Context.** The full-history file sits behind an OpenStreetMap login, and every refresh would need Henry. Geofabrik's public Ontario page (moved to `north-america/canada/ontario/index.html`) also lists a snapshot of the map on January 1 of each year from 2014 to 2026 (`ontario-YYMMDD.osm.pbf`, about 280 MB to 1 GB each), with no login.

**Decision.** Decision 3 becomes:

3. **History:** `fetch` downloads the January 1 snapshots, 2014 to the current year, into the raw stage like the current extract. Snapshots already on disk are skipped, because they never change. `build` reads each one with pyosmium, clipped like the current extract, and stages, for each turn restriction and one-way tag, the first and last snapshot that has it. A restriction first seen on January 1 of year Y+1 was mapped during year Y. One already present in 2014 is dated "before 2014".

**Consequences.**
- Dates are accurate to the year. Counts in the year a restriction appeared are uncertain; the features treat a restriction as present from January 1 of the first snapshot that has it, so a count is never given a restriction mapped after it.
- Restrictions mapped before 2014 can't be dated more finely.
- No login and no third-party API; about 8 GB of downloads, kept in the gitignored data folder. Snapshots hold no contributor user names.
- Amendment 1 is superseded; its full-history reader isn't built.

**Action items.**
1. [x] Henry: accept this amendment. Accepted 2026-12-09.
2. [ ] #30: build the snapshot fetch and staging in place of ohsome; update data-sources.md.
