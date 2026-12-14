# OpenStreetMap coverage of the Study Area

**Date:** 2026-12-08
**Issue:** [#26](https://github.com/henryw-ithers/traffic-simulator/issues/26) (milestone 2 part 2a, spec [#25](https://github.com/henryw-ithers/traffic-simulator/issues/25))
**Sources:** Geofabrik Ontario extract downloaded 2026-12-08 (data timestamp 2026-12-07 21:21 UTC), Toronto Centreline and Traffic Signals Tabular as downloaded for milestone 1. OpenStreetMap data © OpenStreetMap contributors, ODbL 1.0.

This report comes before any OpenStreetMap feature is built (user story 4 on #25). It shows how much of each tag the part 2 features can rely on. If a tag's coverage is low, its feature group still runs as decided, and the part 2 write-up reports the coverage.

## How it was measured

`traffic-sim coverage` writes `osm_coverage.csv` from the staged OpenStreetMap tables (see [data-sources.md](../data-sources.md#openstreetmap)).

- An **approach** is one end of a Centreline road segment at a Study Area intersection: the road a car arrives on.
- Each Centreline segment is **matched** to the OpenStreetMap road nearest its quarter, half and three-quarter points, if all three are within 20 m.
- An approach **has a tag** if its matched road carries it. An approach with no match counts as untagged.
- **Signalized** approaches are those at intersections with a full traffic signal (not a pedestrian crossing).

The matching looks sound. On arterials, collectors and local streets, the first word of the OpenStreetMap name agrees with the Centreline street name for 93 to 99% of matches, and the median distance between them is under 1 m.

## Tags on approaches (percent of approaches)

| Approaches | Count | Matched | `lanes` | `turn:lanes` | `parking:*` | `maxspeed` | `oneway` |
|---|---:|---:|---:|---:|---:|---:|---:|
| All | 39,528 | 96.4 | 83.9 | 4.0 | 5.3 | 55.8 | 25.6 |
| Signalized | 3,433 | 88.1 | 87.3 | 15.3 | 8.8 | 71.7 | 27.6 |
| Major Arterial | 5,125 | 90.6 | 90.0 | 15.0 | 9.0 | 75.9 | 36.2 |
| Minor Arterial | 2,769 | 95.1 | 94.2 | 13.5 | 11.0 | 80.6 | 11.3 |
| Collector | 4,335 | 97.1 | 95.8 | 3.2 | 9.4 | 75.2 | 21.9 |
| Local | 17,876 | 99.0 | 97.4 | 0.2 | 4.8 | 58.8 | 24.6 |
| Laneway | 5,940 | 97.9 | 26.1 | 0.0 | 0.7 | 4.6 | 7.3 |
| Expressway | 978 | 91.9 | 91.9 | 13.2 | 0.2 | 91.1 | 91.9 |
| Expressway Ramp | 922 | 93.6 | 93.0 | 9.1 | 0.4 | 52.6 | 93.4 |

`osm_coverage.csv` also has the smaller road classes (Other, Pending, ramps, access roads, busways).

## Turn restrictions

- **Relations in total:** 2,329 turn-restriction relations use a road inside the Study Area's bounding box plus about 1 km.
- **Joined to an intersection:** 1,434 of them are joined to a Study Area intersection.
- **Peak-hour bans:** 813 have no plain `restriction` tag, only `restriction:conditional`. These are time-limited bans, such as rush-hour turn bans.
- **Everything else:** most of the rest are `no_left_turn` (662) and `no_u_turn` (432).

## What it means for part 2

- **Lanes (group 1):** `lanes` is well covered on the roads that matter: about 90% of arterial approaches and 87% of signalized ones.
  - `turn:lanes` covers only about 15% of signalized approaches. Turn-lane counts will mostly be unknown.
  - `parking:*` tags cover under 10% of approaches. Effective lanes will mostly come from the researched by-law rules and the road-class defaults that #25 planned, and the source column will show it.
- **Speeds:** `maxspeed` covers about three-quarters of arterial and collector approaches. The written-down defaults by road class fill the rest.
- **One-way streets:** OpenStreetMap leaves `oneway` off two-way streets, so its low share is expected. Group 3 uses the Centreline's one-way code.
- **Restriction dates:** the ohsome history isn't downloaded yet, so restrictions can't be dated. ohsome's v2 API needs an API key (see data-sources.md).
- **Unmatched approaches:** about 12% of signalized approaches have no matched road, against 4% of all approaches. Big junctions are mapped as separate carriageways and turn lanes, which the 20 m rule can miss.

## Lane feature sources (issue #31)

Share of examples (one row per hourly movement) whose lane features came from each source, on the examples built 2026-12-09. *Tagged* is OpenStreetMap, *researched* the by-law rush-hour rules, *assumed* the defaults by road class.

| Examples | Count | Lanes from OSM | Parking tagged | Parking researched | Parking assumed |
|---|---:|---:|---:|---:|---:|
| Study Area | 1,180,476 | 78.9% | 5.2% | 11.3% | 83.5% |
| All (citywide) | 2,689,512 | 50.2% | 2.5% | 5.0% | 92.5% |

Outside the Study Area (1,509,036 examples), 27.6% have lanes from OpenStreetMap, and almost none have parking from a tag (0.3%) or a researched rule (0.1%); the rest take the defaults. (Corrected 2026-12-13: this sentence said outside rows had no OpenStreetMap road, which the table above contradicts.) `turn:lanes` gives turn-lane counts for 10.3% of Study Area examples. On weekdays at approaches with a researched rule, effective lanes average 1.67 to 1.72 in the 07:00, 08:00, 16:00 and 17:00 hours against 1.07 to 1.13 at midday.
