# Milestone 1: data pipeline and Study Area coverage

**Data downloaded:** 2026-12-04. **Produced by:** `traffic-sim fetch`, `traffic-sim build` and `traffic-sim coverage` ([issue #1](https://github.com/henryw-ithers/traffic-simulator/issues/1)).

## Headline

**619 of 877 Study Area signals have a TMC under their current layout and run on TransSuite.**

576 of the 619 rely on an assumed layout (`layout_assumed`: no recorded layout history, and a count within 5 years of the newest count in the data). The other 43 have a count taken after a recorded layout change. All 619 meet the data conditions of the Simulation Area rule in [ADR-0014](../adr/0014-signal-timing-source.md).

### Update, 2026-12-04: Study Area extended

After this write-up, on 2026-12-04, the Study Area was extended west to the Humber River and north to Highway 401 west of Keele St, taking in Weston and Black Creek. The numbers in the rest of this page describe the original Study Area and are kept as a record. Rebuilt from the same downloads with the new polygon:

- **680 of 989 Study Area signals have a TMC under their current layout and run on TransSuite.** 631 of the 680 pass only through `layout_assumed`; the other 49 have a count after a recorded layout change. The layout history was extended to the new area the same day: the Crosstown west of Keele St to Mount Dennis, Eglinton / Keelesdale Rd, and the Bloor St W cycle tracks from Keele St to the Humber River (see [data-sources.md](../data-sources.md#layout-history)).
- The 989 full traffic signals are 921 TransSuite, 60 SCATS, 2 SCOOT and 6 with no signal system.
- The Study Area holds 14,183 TMCs at 2,841 counted intersections. 77 midblock count locations, 77 midblock signals and 11 ambiguous signals are unmatched.
- 1,464 of the TMCs have a recorded layout history: 268 were taken during a Construction Period and 1,125 before the current layout.

The coverage map further down was redrawn for the extended Study Area. In it, 1,118 of the 2,841 counted intersections were last counted in 2024 or later and 463 not since 2010 or earlier; the TMCs run from 1984 to November 2026, with the most in 2022, at 1,125. The paragraph under the map describes the original Study Area.

## The question

The later milestones need two things from Toronto Open Data:

- the Volume Model trains on every Turning Movement Count (TMC) in the city, so the counts have to be clean, typed and joined to the Centreline;
- a Simulation Area needs signals with a recent count taken under the road layout that exists today, on a controller whose timing can be reproduced.

So this milestone asks how well the Study Area (Keele St and Parkside Dr east to the Don Valley, Lawrence Ave south to the lake) is covered by recent counts, and how many of its signals could go into a Simulation Area.

## Method

The pipeline follows [ADR-0010](../adr/0010-data-platform.md): raw files exactly as downloaded, staged tables with one typed Parquet file per source, and marts that join them. DuckDB with its spatial extension does every transform.

1. `fetch` downloads the TMC decade files, the Centreline segments and Intersection File, Traffic Signals Tabular and the signal timing feed into dated folders.
2. `build` reshapes the TMCs from the City's wide layout into one row per count, 15-minute bin, approach, movement and mode, and adds clock-hour totals.
3. Count locations and signals are matched to Centreline intersections by the City's own IDs, falling back to the nearest intersection within 30 m when the ID is missing or retired. Locations that can't be matched go to rejects tables with a reason.
4. Every count is tagged against a hand-entered layout history ([ADR-0013](../adr/0013-layout-history-format.md)): whether a Construction Period covered its date, and whether the intersection's layout has changed since.
5. The signals mart gets the screening fields from [ADR-0014](../adr/0014-signal-timing-source.md), and [`docs/queries/screening.sql`](../queries/screening.sql) applies the rule.
6. `coverage` writes the summary, the per-location layout flags, the data-quality findings and the map below. The headline's N is the row count of the screening query itself.

Every staged and mart table records the source datasets and download dates it came from.

## Map and counts by year

![Study Area coverage: counted intersections by year of latest TMC, full traffic signals by screening result, and Study Area TMCs by year](milestone-1-coverage-map.png)

The left panel shows the 2,484 counted intersections in the Study Area, coloured by the year of their latest count. 1,014 were last counted in 2024 or later, and 396 not since 2010 or earlier. The right panel shows the 877 full traffic signals (pedestrian signals excluded). The 43 signals with a count under their current layout sit on Yonge St, Eglinton Ave and King St, the only streets with recorded layout changes. The bar chart counts the Study Area's 12,747 TMCs by year, from 1984 to November 2026. 2022 had the most, at 1,074.

## Numbers

### Signals

| Study Area full traffic signals | Count |
|---|---|
| All (M) | 877 |
| TransSuite | 812 |
| SCATS | 57 |
| SCOOT | 2 |
| No signal system | 6 |

| Screening result | Count |
|---|---|
| Passes the screening rule (N) | 619 |
| of which, a count after a recorded layout change | 43 |
| of which, only through `layout_assumed` | 576 |
| TransSuite, no qualifying count | 193 |
| SCATS, SCOOT or no system | 65 |

Of the 193 TransSuite signals without a qualifying count, 40 have no matched Centreline intersection. The other 153 have no count in the last 5 years of the data, or only counts taken before their current layout.

### Counts

| Study Area TMCs | Count |
|---|---|
| All, 1984 to 2026 | 12,747 |
| At intersections with no recorded layout history | 11,490 |
| Taken during a Construction Period | 250 |
| Taken before the current layout | 954 |

The 1,257 counts with known history are at 131 intersections on Eglinton Ave, Yonge St and King St. The 125 intersections with counts during construction or before their current layout are listed in `data/coverage/layout_flags_by_location.csv`.

Citywide, the pipeline holds 31,178 TMCs. 6,176 count locations matched a Centreline intersection by ID and 4 by nearest intersection; 279 midblock locations were rejected, 67 of them in the Study Area. In the Study Area, 68 midblock signals and 11 signals with more than one intersection within 30 m were also left unmatched.

### Timing feed

The City's signal timing feed has been frozen since 2026-09-04 ([ADR-0014](../adr/0014-signal-timing-source.md)). Its one file holds phase events from a single day, 2024-06-20. When this summary was produced the archive had 1 snapshot from 1 check, made on 2026-12-04. Screening doesn't use the feed.

### Data-quality findings

`data/coverage/data_quality_findings.csv` lists every cross-dataset mismatch the pipeline found, citywide, with the PX number, the published ID and the distance to the matched intersection. It's the basis for a report to the Open Data team.

| Finding | Count |
|---|---|
| Signal at an intersection with no `NODE_ID` | 32 |
| Signal `NODE_ID` missing from the Intersection File | 18 |
| TMC location ID missing from the Intersection File | 4 |
| Signal more than 100 m from the intersection its `NODE_ID` names | 8 |
| TMC location more than 100 m from the intersection its ID names | 0 |

The largest location mismatch is PX 2749, published 316 km from its intersection. These matches are reported and kept.

## Limitations

- **Most passes rest on an assumption.** 576 of the 619 passing signals pass through `layout_assumed`. The layout history covers only Eglinton Ave, the Yonge St cycle tracks and King St, so a signal elsewhere passes whenever it has a recent count. Bike lanes, streetscape rebuilds and other changes that aren't in the file will make some of those counts describe an older road. Milestone 3 checks each chosen signal's layout against current imagery.
- **The timing feed is frozen.** The archive can't show timing history, and no signal's timing comes from it. The Baseline Controller's timing comes from City sheets and field timing ([ADR-0014](../adr/0014-signal-timing-source.md) section 2).
- **Construction envelopes are coarse.** The Eglinton Crosstown construction is one period, 2011-11-09 to 2026-02-08, for the whole corridor, because per-station dates aren't published in one place. Some counts flagged as during construction may have been taken at intersections where work had finished or not yet started. Events whose sources give only a month or season are entered with a construction period covering that whole month or season.
- **Some locations are rejected.** Midblock counts and signals aren't matched to intersections, and signals with two or more intersections within 30 m are left unmatched instead of guessed. Matches by ID aren't distance-checked, so a wrong published location keeps its match and shows up only in the findings file.
- **Many hours are partial.** Most TMCs cover 8 hours with gaps, so 24,496 of the Study Area's 123,804 counted clock hours have fewer than four 15-minute bins. The hourly mart keeps them with `is_full_hour` false.
- **Coverage depends on the data date.** The `layout_assumed` window is measured from the newest count (2026-11-24), so the numbers change as the City publishes counts and as layout events are added.

The Study Area boundary is unchanged. Any shrink is Henry's decision, made as an edit to `python/src/traffic_sim/reference/study_area.geojson`.

## Reproducing

From `python/`:

```bash
uv run traffic-sim fetch
uv run traffic-sim build
uv run traffic-sim coverage    # writes data/coverage/
```

The map above is `data/coverage/coverage_map.png`, copied here.

Contains information licensed under the Open Government Licence - Toronto.
