# Turn graph: per-direction routes and movement betweenness

**Date:** 2026-12-09
**Issue:** [#32](https://github.com/henryw-ithers/traffic-simulator/issues/32) (milestone 2 part 2a group 4, spec [#25](https://github.com/henryw-ithers/traffic-simulator/issues/25))
**Sources:** Toronto Centreline and TMCs as downloaded for milestone 1 (2026-12-04), Geofabrik Ontario extract downloaded 2026-12-08 (`maxspeed`, turn restrictions), Geofabrik's January 1 snapshots of Ontario for 2014 to 2026 downloaded 2026-12-09 (restriction dates). OpenStreetMap data © OpenStreetMap contributors, ODbL 1.0.

## What the features are

Part 1's through-route features describe an intersection, the same in every direction. A **turn graph** describes movements. Its nodes are road segments in each direction you can drive them (a two-way street gives two nodes, a one-way street one), and its edges are the turns from one segment onto the next at an intersection. U-turns are left out, and so are turns banned all day by an OpenStreetMap turn restriction. How the columns are built is in [data-sources.md](../data-sources.md#volume-model-examples).

- **`onward_route_km`**: how far the road the movement turns onto carries on, in the direction of travel. From the exit leg it follows the same "straightest on" pairing as part 1's strokes (continuations file included), as long as that turn is allowed; where it isn't, or the road end has no partner, it takes the straightest allowed turn within 60 degrees (so westbound Dupont St carries on into Dundas St W). It stops where no such turn is left. Null where the exit leg is one-way towards the intersection.
- **`movement_betweenness`**: the share of shortest routes, by distance, between directed segments that make this movement's turn. Estimated from 500 seeded source segments. 0 for a turn the graph doesn't have (banned, or the wrong way along a one-way).
- **`movement_betweenness_time`**: the same by travel time, each segment's length over its speed. The speed is OpenStreetMap's `maxspeed` on the matched road where it is tagged, else a default by road class from [`speed_defaults_by_road_class.csv`](../../python/src/traffic_sim/reference/speed_defaults_by_road_class.csv) (Henry's decision, 2026-12-10: Major Arterial 50 km/h, Minor Arterial, Collector and Pending 40, Local and Other 30, each class's median posted `maxspeed`; Minor Arterial and Pending were 50 in the first run).

The fixture test in `tests/test_turn_graph.py` builds a small Dupont junction: westbound Dupont bearing right onto Dundas gets Dundas's 2 km onward; southbound Dundas turning onto Dupont gets only Dupont's 300 m, though part 1's stroke merges the two streets in both directions.

### Point in time

Turn restrictions are dated as for `turn_banned` ([#30](milestone-2-turn-restrictions.md)), then rounded up to a January 1 (a restriction dated by a mid-year layout change is used from the next January 1). Each date on which the set of known restrictions changes gives its own graph, 13 in all plus the graph with none. A count uses the graph of every restriction known before its date; `turn_graph_known_from` records that graph's latest date for the leak audit, and the audit checks it is before the count date. One-ways and speeds are today's, as for part 1's through routes and #29's one-way features.

### Speed sources

Share of surface road segments whose speed comes from OpenStreetMap `maxspeed` (the rest use the default). The extract is clipped to the Study Area plus a buffer, so outside it nearly every segment uses the default.

| Road class | Segments | From `maxspeed` | From `maxspeed`, Study Area | Median posted km/h |
|---|---:|---:|---:|---:|
| Local | 24,826 | 35% | 59% | 30 |
| Collector | 6,355 | 36% | 75% | 40 |
| Major Arterial | 5,833 | 49% | 76% | 50 |
| Minor Arterial | 3,547 | 52% | 80% | 40 |
| Other | 2,099 | 8% | 24% | 20 |
| Pending | 652 | 24% | 52% | 40 |

The median is over segments with a posted `maxspeed` only. (The first version of this table took it over all segments, defaults included, which hid that most posted Minor Arterials are 40.) Posted limits are mostly inside the Study Area, and the roads using a default mostly lie outside it, where limits tend to be higher, so the defaults may be slow there. With the defaults, 83% of segments (82% of length) are at 40 km/h or less; among posted segments alone, 87%.

## Corridor check

[`scripts/through_route_check.py`](../../python/scripts/through_route_check.py), rerun 2026-12-09 (`data/corridor32.txt`). Part 1's columns are unchanged: stroke length and intersection betweenness percentiles within the corridor's road class. The new columns take the corridor's movement: the turn from its first street onto its second, the one that leads on to its third street if it has one, else the straightest; across a jog or a short piece between them (under 200 m), the road's own continuation. Each percentile is among Study Area turns from roads of the same class, on today's restrictions.

| Route | Expect | Road class | Stroke pct (part 1) | Betweenness pct (part 1) | Onward km | Onward pct | Movement pct (distance) | Movement pct (time) |
|---|---|---|---:|---:|---:|---:|---:|---:|
| Dovercourt Rd / Oakwood Ave | high | Minor Arterial | 73 | 34 | 2.6 | 66 | 32 | 50 |
| Jameson Ave / Lansdowne Ave | high | Minor Arterial | 65 | 31 | 4.2 | 78 | 19 | 81 |
| Howard Park Ave / Dundas St W | high | Minor Arterial | 95 | 83 | 9.0 | 90 | 10 | 9 |
| Dupont St / Dundas St W | high | Major Arterial | 14 | 61 | 7.2 | 67 | 77 | 63 |
| Avenue Rd / Queen's Park / University Ave | high | Major Arterial | 5 | 22 | 4.6 | 58 | 61 | 67 |
| Spadina Ave / Spadina Rd | high | Major Arterial | 2 | 27 | 1.2 | 35 | 55 | 63 |
| Carlton St / College St | high | Major Arterial | 52 | 29 | 14.4 | 87 | 62 | 48 |
| Queen St W / The Queensway | high | Major Arterial | 69 | 70 | 10.6 | 78 | 86 | 57 |
| King St W / Roncesvalles Ave | high | Major Arterial | 94 | 11 | 10.3 | 78 | 24 | 53 |
| Dundas St W / Roncesvalles Ave | high | Minor Arterial | 88 | 83 | 5.4 | 83 | 90 | 86 |
| Bloor St E / Prince Edward Viaduct / Danforth Ave | high | Major Arterial | 78 | 98 | 20.8 | 95 | 100 | 94 |
| Parliament St / Bloor St E / Prince Edward Viaduct / Danforth Ave | high | Major Arterial | 69 | 89 | 21.3 | 96 | 88 | 82 |
| Laird Dr / Leaside Bdge / Millwood Rd | high | Major Arterial | 12 | 79 | | | | |
| Front St E / Wellington St E | high | Minor Arterial | 43 | 32 | 1.6 | 51 | 85 | 64 |
| Chaplin Cres / Davisville Ave | high | Collector | 86 | 92 | 1.9 | 77 | 98 | 98 |
| Jarvis St / Mount Pleasant Rd | high | Major Arterial | 16 | 32 | 6.7 | 66 | 58 | 74 |
| Annette St / Dundas St W | low | Minor Arterial | 56 | 74 | 6.8 | 87 | 48 | 48 |
| Parkside Dr / Keele St | low | Major Arterial | 38 | 9 | 16.0 | 90 | 47 | 70 |
| South Kingsway / The Queensway | low | Major Arterial | 1 | 40 | 17.3 | 92 | 0 | 0 |

What it shows:

- **Part 1's misses mostly move up.** #25 named Spadina, Avenue/University, Dupont/Dundas W and King/Roncesvalles. By travel-time betweenness they sit at the 63rd, 67th, 63rd and 53rd percentiles (part 1: 27, 22, 61 and 11). Onward length lifts Avenue/University (58) and Dupont/Dundas W (67) but not Spadina (35): Spadina Rd ends at Dupont, 1.2 km on.
- **Parliament northbound onto Bloor and over the viaduct** ranks near the top on every new measure (onward 21.3 km, 96th percentile; 88th and 82nd on betweenness). Only the northbound right turn is scored, so the check doesn't show the other direction scoring lower.
- **Travel time changes the picture, not always for the better.** It lifts Jameson/Lansdowne (19 to 81), King/Roncesvalles (24 to 53) and Jarvis/Mount Pleasant, but it also lifts Parkside/Keele (47 to 70), which Henry expects low. Howard Park / Dundas W ranks low on both betweenness measures (10 and 9), against its high stroke length.
- **Onward length doesn't separate the low group.** Parkside onto Keele (16.0 km) and South Kingsway onto The Queensway (17.3 km) continue onto long roads, so they rank high: the measure says how far the road goes, not whether traffic stays on it. The low group's betweenness is better: South Kingsway's movement is at 0 (no shortest route uses it), Annette and Parkside near the middle. Henry kept it as it is (2026-12-10): the model leans on it (shuffling it raised validation MAE by about 8.4 in the #32 run), and the betweenness columns separate the low group.
- **Laird Dr / Leaside Bdge** has no movement: the script found no turn from Laird Dr onto Leaside Bdge, nor a continuation within 200 m. Not investigated.

## Coverage in the examples

Of 2,689,512 examples (all rows, before the split), 1,953,698 (73%) have `onward_route_km` and 2,022,480 (75%) the betweenness pair; the rest are at intersections or approaches with no surface road leg on the side the TMC names (expressway ramps, laneways, legs off the compass axis). 10.6% of rows have a movement betweenness of 0. 990,642 rows use a graph with at least one dated restriction; counts before 2014 use the graph with none.

## Comparison run

[`lightgbm_part2a_turn_graph.yaml`](../../python/configs/ablation/lightgbm_part2a_turn_graph.yaml) is the part 2a base plus `onward_route_km`, `movement_betweenness` and `movement_betweenness_time`, with the base's learning rate (0.1), round cap (8,000) and early stopping. Validation only, median quantile (`--q50-only`), 2026-12-09, MLflow run 50b65c08, best iteration 4,273 (base 1,552). MAE is in vehicles per hour; GEH < 5 is the share of rows with a GEH statistic under 5. The leak audit passed on these examples first, including the new check that no row's graph holds a restriction known only on or after its count date.

| Validation rows | n | MAE | Base MAE | Change | GEH < 5 | Base GEH < 5 |
|---|---:|---:|---:|---:|---:|---:|
| Overall | 375,084 | 48.46 | 56.80 | −8.34 | 0.727 | 0.671 |
| Unseen intersections | 209,976 | 57.88 | 65.94 | −8.06 | 0.663 | 0.597 |
| 2024 rows, other intersections | 165,108 | 36.49 | 45.17 | −8.68 | 0.808 | 0.766 |

Under #25's single-group rule (lower validation MAE by at least 0.5, and unseen intersections no more than 0.5 worse) the group is kept. The gain is the largest of any single group so far, more than twice the one-way group's (−3.78), and far beyond run-to-run noise (about 0.6). Part of it overlaps the one-way group: a movement into a one-way the wrong way has no onward route and zero betweenness. The rest is what part 1's intersection-level features couldn't give: a value per approach and movement, so a busy through movement and a quiet turn at the same intersection differ. The drop-one runs (#25) will show how much survives beside the one-way and turn-restriction groups.

Every input comes from the Centreline, OpenStreetMap and the restriction dates, none from counts, so the gain isn't a label leak. Today's one-ways and speeds for old counts is a train/serve skew, as for #29.

## Known limits

- **Today's one-ways and speeds** for every count year, as part 1's through routes use today's Centreline. Vision Zero lowered many limits from 2019 on, so older counts see today's slower speeds. 51% of example rows are before 2014, where no OpenStreetMap snapshot exists; the 2014+ snapshots could date the 10% from 2014 to 2018. Henry kept today's for now (2026-12-10).
- **Time-limited restrictions stay in the graph**: only all-day bans remove a turn. Peak-hour bans are in `turn_banned`. 816 of the 2,329 OpenStreetMap restrictions are time-limited; they cover 7,446 of the 22,377 banned count rows. Henry kept them out of the graph for now (2026-12-10); separate peak graphs are a test to try if #36 keeps the turn graph group.
- **Restrictions are dated to the year**, and a mid-year layout-change date is pushed to the next January 1, so a restriction can enter the graph up to a year late. Never early.
- **No turn penalties**: travel time is only length over speed, so a left turn costs nothing more than straight on.
- **500 sources per graph.** Part 1's intersection betweenness used 1,000; the turn graph has about 83,000 nodes and 14 graphs, two weightings each, so 500 sources make about 14,000 shortest-route searches at about 0.11 s each in plain Python, roughly 25 minutes; the whole examples build took 30 minutes on 2026-12-09. The same seeded sources are used in every graph, so the graphs differ only by their restrictions. Quiet movements' values are noisy. Henry kept 500 for now (2026-12-10), rather than adding scipy as a direct dependency for more sources; revisit if #36 shows the turn graph features carrying the model.
- **Divided roads and slip lanes**: the restrictions that give false bans in `turn_banned` ([#30](milestone-2-turn-restrictions.md#known-limits)) also remove turns from the graph.
