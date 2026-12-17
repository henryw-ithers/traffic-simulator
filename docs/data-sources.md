# Data sources

**Last updated:** 2026-12-09 (OSM history from Geofabrik's January 1 snapshots instead of ohsome, ADR-0016 amendment 2, and turn restrictions in the examples, issue #30; OpenStreetMap from Geofabrik, the OSM coverage report and the station list from the TTC GTFS, issue #26). 2026-12-04: milestone 1 finished; Study Area coverage is in the [milestone 1 write-up](results/milestone-1-data-pipeline.md); the Study Area was extended west to the Humber River and north to Highway 401 west of Keele St the same day). OSM findings below date from the 2026-07-06 audit of the old corridor.
**OSM coverage evidence:** [osm-lane-audit.md](osm-lane-audit.md)

Raw and derived data are never committed; `/data` is gitignored. Toronto Open Data is the primary source. Other free, openly licensed sources are added when a specific need calls for them and are listed here with their licences.

The pipeline commands cover every Toronto Open Data source below. The OSM scripts, used from milestone 3, still use the old corridor's bounding box, `(-79.475, 43.650, -79.395, 43.745)`.

```bash
cd python
uv sync --all-extras
uv run traffic-sim fetch                            # → /data/raw/ (pipeline sources, OSM, TTC GTFS)
uv run traffic-sim build                            # → /data/staged/, /data/marts/
uv run traffic-sim coverage                         # → /data/coverage/
uv run python scripts/fetch_corridor_osm.py         # → /data/osm/
uv run python scripts/audit_osm_lanes.py            # → docs/osm-lane-audit.md
```

`fetch` and the OSM fetch script skip files that already exist unless given `--force`. The audit script has no options; its signals, TMC and Bluetooth sections read files from an older fetch script that the pipeline replaced, so only its OSM section can be regenerated as it stands.

`traffic-sim coverage` reads the marts and writes four files to `/data/coverage/`:

- `coverage_summary.csv`: the Study Area summary as `measure, group, value` rows. It covers full traffic signals by `SIGNALSYSTEM`, the screening result (`screening_pass` is the row count of [`docs/queries/screening.sql`](queries/screening.sql); it and its split into passes with a TMC under the current layout and passes via `layout_assumed` also appear as `_percent` rows, out of the Study Area's full traffic signals), TMCs by year, counts during a Construction Period or before the current layout, match rejects by reason, and the timing archive's checks and snapshots (`timing_feed_last_change_seen` is the date of the last change the archive's checks log saw).
- `layout_flags_by_location.csv`: Study Area intersections with counts during a Construction Period or before the current layout.
- `data_quality_findings.csv`: every cross-dataset mismatch, citywide, for reporting to the City. Findings are signals at an intersection with no `NODE_ID`, signal `NODE_ID`s and TMC location IDs missing from the Intersection File, and signals or TMC locations matched by ID but more than 100 m (`LOCATION_MISMATCH_M`) from that intersection. Those matches are kept.
- `coverage_map.png`: counted intersections by year of latest count, full traffic signals by screening result, and TMCs by year.
- `osm_coverage.csv`: OpenStreetMap coverage of Study Area approaches (see [OpenStreetMap](#openstreetmap)).

Every file carries a `provenance` column naming the source datasets and download dates. The marts also depend on the two reference files in `python/src/traffic_sim/reference/` (the Study Area and the layout history), which the column doesn't record; their git history is their provenance.

## Licences

| Source | Licence | Attribution |
|---|---|---|
| City of Toronto Open Data | [Open Government Licence – Toronto](https://open.toronto.ca/open-data-license/) | "Contains information licensed under the Open Government Licence – Toronto." Some packages show no licence in their CKAN metadata; Toronto Open Data's blanket licence applies. |
| OpenStreetMap | [ODbL 1.0](https://www.openstreetmap.org/copyright) | "© OpenStreetMap contributors". Share-alike: a published derived database, such as a SUMO network built from OSM, must be ODbL-compatible. |
| Geofabrik extracts | ODbL 1.0 (OpenStreetMap data) | "© OpenStreetMap contributors"; Geofabrik redistributes OSM data under the same licence. |
| Geofabrik January 1 snapshots | ODbL 1.0 (OpenStreetMap data) | "© OpenStreetMap contributors". Public, no login; no contributor user names. |
| Archived TTC GTFS timetables: GTFS Data Exchange (2009 to 2016), the Wayback Machine's captures of the City's download URLs (2015 on) and of TransitFeeds' copies (2020) | The City's open data terms in force when each was published. 2013 on: the City's Open Data Licence v2.0 (text read on the Wayback Machine's 2013-05-20 capture of the City's licence page), then Open Government Licence – Toronto, which replaced it. 2009 to 2012: the City's "Open Data Terms of Use" (**unverified**: no capture of their text was found; the 2010 open data page links them as "Full Details of the terms of use"). The archives add no terms of their own: TransitFeeds says data "is used according to [the provider's] terms & conditions", and each Data Exchange file records it was "Archived from http://opendata.toronto.ca/TTC/routes/OpenData_TTC_Schedules.zip". | "Contains information licensed under the Open Government Licence – Toronto." For the v2.0 era the licence asked for "Contains public sector Datasets made available under the City of Toronto's Open Data Licence v2.0." Credit the archives: GTFS Data Exchange, TransitFeeds (OpenMobilityData) and the Internet Archive's Wayback Machine. |
| Ontario Road Network | [Open Government Licence – Ontario](https://www.ontario.ca/page/open-government-licence-ontario) | Attribution per the licence. Not fetched yet. |

## Road network

### Centreline (Toronto Open Data)

[Toronto Centreline](https://open.toronto.ca/dataset/toronto-centreline-tcl/) is the City's road network, refreshed daily, with about 64,000 segments (checked 2026-11-19). Fields include segment and intersection IDs, street names, address ranges, one-way direction, road class (`FEATURE_CODE`) and geometry. It has no lane counts, lane widths or turn lanes.

City traffic datasets key their locations to Centreline intersections and PX numbers, so the Centreline is the reference that TMCs, signals and model outputs join to. `traffic-sim fetch` downloads the segments and the Intersection File.

### OpenStreetMap

OSM supplies lane-level detail for the SUMO network ([ADR-0009](adr/0009-simulator-sumo.md)). For the old corridor (bbox above), `lanes` tagging covers 98 to 100% of the roads that matter, `turn:lanes` about 30 to 40% of arterials, and `maxspeed` 25 to 100% depending on the street. There are 753 turn-restriction relations in the bbox; they're fetched separately because osmnx graphs drop relations. Details are in the [audit](osm-lane-audit.md).

From milestone 2 part 2 ([ADR-0016](adr/0016-openstreetmap-acquisition.md)), OSM also supplies Volume Model features, through the pipeline commands:

- **Today's map.** `traffic-sim fetch` downloads [Geofabrik's Ontario extract](https://download.geofabrik.de/north-america/canada/ontario.html) (`ontario-latest.osm.pbf`, about 1 GB) to `/data/raw/geofabrik-ontario/<download date>/`, streamed to disk, skipped once downloaded unless `--force`. Geofabrik's own data timestamp is read from the extract's header at build time.
- **History** ([ADR-0016 amendment 2](adr/0016-openstreetmap-acquisition.md#amendment-2-history-from-geofabriks-yearly-public-snapshots)). `fetch` also downloads Geofabrik's snapshot of Ontario on January 1 of each year from 2014 to the current year (`ontario-YY0101.osm.pbf`, about 280 MB to 1 GB each, about 8 GB in all) to `/data/raw/geofabrik-ontario-snapshots/<download date>/`. A snapshot never changes, so each is downloaded once, even with `--force`. With none on disk, `build` prints a message and skips `osm_first_seen`. The ohsome API that ADR-0016 first chose was dropped (its keyless v1 shut down on 2026-11-30), and so was amendment 1's full-history file (it needs an OpenStreetMap login).
- **Staging.** `traffic-sim build` reads the latest extract with pyosmium and writes:
  - `staged/osm_ways.parquet`: every `highway` way with a node in the Study Area's bounding box plus the buffer (`osm_way_id`, `highway`, `name`, `tags` as a map, `geometry`, `osm_timestamp`).
  - `staged/osm_turn_restrictions.parquet`: every `type=restriction` relation using one of those ways (`restriction`, `tags`, `from_way_id`, `via_node_id`, `via_way_ids`, `to_way_id`, `via_location`), with `centreline_intersection_id`, the Centreline intersection within 30 m of its via node (null if none, or if the via is a way).
  - `staged/osm_segment_ways.parquet`: each Centreline road segment's OSM way: the car road (motorway to residential, links, living streets and service roads) nearest the segment's quarter, half and three-quarter points, all within 20 m, so a cross street never matches. Divided roads mapped as two one-way ways match whichever carriageway is nearer.
  - `staged/osm_first_seen.parquet`, from the snapshots, each clipped like the extract, and today's extract: per history (`turn_restrictions` for restriction relations, `oneway` for ways with a `oneway*` tag) and element, `first_seen` and `last_seen` (the first and last snapshot that has its restriction or `oneway*` tags; today's extract counts as a snapshot dated by its data timestamp), `tags_since` (the first snapshot of its latest unbroken run with today's tags unchanged) and `value` (the latest `restriction` or `oneway` value). Dates are accurate to the year: a tag first in the snapshot of January 1, Y+1 was mapped during Y, and one already in the 2014 snapshot is "before 2014". A restriction deleted before a snapshot isn't in it. A way split in OSM gets a new ID, so its first-seen date is the split's, not the tag's.

  Every table records the extract's (and the snapshots') download date in `provenance`.
- **Coverage.** `traffic-sim coverage` writes `osm_coverage.csv` (`measure, group, value, provenance`): for Study Area approaches (a Centreline road segment's end at a Study Area intersection), `approaches`, `matched_percent` and the percentage whose matched way has `lanes` (or `lanes:*`), `turn:lanes*`, `parking:*`, `maxspeed*` and `oneway` tags, for `all`, `signalized` (the intersection has a full traffic signal) and each Centreline road class; then `turn_restriction_relations` staged (`within_buffer`) and joined to a Study Area intersection. An approach with no matched way counts as untagged. OSM leaves `oneway` off two-way streets, so its share is low by convention. The 2026-12-08 result is in the [OSM coverage report](results/milestone-2-osm-coverage.md).

### Ontario Road Network

The [ORN](https://data.ontario.ca/en/dataset/ontario-road-network-orn-composite) has a number-of-lanes attribute and is updated monthly (checked 2026-11-19). It has no turn lanes. It may help fill or cross-check OSM lane counts. Coverage of Toronto arterials is unchecked.

### Existing Toronto SUMO work

[TorontoSUMONetworks](https://github.com/Jahandad-Baloch/TorontoSUMONetworks) (MIT) builds SUMO networks from OSM and the Centreline, converts City signal timing, and has hooks for multi-agent RL. It publishes code, not built networks. It's the reference for this project's network build. Other Toronto SUMO projects found (checked 2026-11-19) cover only downtown or single intersections.

## Turning Movement Counts

[Traffic Volumes – Multimodal Intersection Turning Movement Counts](https://open.toronto.ca/dataset/traffic-volumes-at-intersections-for-all-modes/) (CKAN package `811c4c10-7e5d-4c76-8d42-dab4e31c8265`) has vehicle, bike and pedestrian counts by approach and movement from 1984 to the present, refreshed often. Most counts cover 8 or 14 hours on a single day.

These are the Volume Model's training data and the simulation's calibration target. The old corridor bbox holds 314 counted locations, and every key junction there has a recent 14-hour count, for example Allen/Eglinton W and E on 2026-03-24. Study Area coverage is in the [milestone 1 write-up](results/milestone-1-data-pipeline.md).

Counts taken before a junction's current layout was built describe a different road. Eglinton Ave was under Crosstown construction for years, so the turning-volume marts tag every count against the [layout history](#layout-history).

## Signals

[Traffic Signals Tabular](https://open.toronto.ca/dataset/traffic-signals-tabular/) lists about 2,550 signals with their PX number, signal system (`SIGNALSYSTEM`) and control mode (`CONTROL_MODE`), plus a data dictionary. `traffic-sim fetch` downloads the `- 4326.csv` file resource (`aeda8fd7-e1d6-4d34-b62a-a7d6be10cc96`) and the readme (`8098ddfa-ec61-4c23-afd7-76830be73e4e`) to `/data/raw/traffic-signals-tabular/<download date>/`. The file CSV is used rather than the datastore dump because the dump has embedded newlines that DuckDB's strict CSV parser rejects. The readme (last updated 2022) is out of date: it doesn't document the `SCATS` signal system or the `SA1`, `FA`, `PA - MPS` and `PA - IPS` control modes found in the data. `traffic-sim build` writes `staged/signals.parquet` and `marts/signals.parquet`, which flags each signal as inside or outside the Study Area and as `adaptive` (true for `SCATS` and `SCOOT`, false for `TransSuite`, null where `SIGNALSYSTEM` is `None`; [ADR-0014](adr/0014-signal-timing-source.md)). A signal matches its Centreline intersection by `NODE_ID`. A signal with no `MIDBLOCK_ROUTE` whose `NODE_ID` is missing or not in the Intersection File falls back to the nearest intersection within 30 m, with the same rules as TMC count locations; midblock signals without a usable `NODE_ID` stay unmatched. `marts/unmatched_signals.parquet` lists the rest with a reason.

For Simulation Area screening ([ADR-0014](adr/0014-signal-timing-source.md) section 1), the signals mart also has `latest_current_layout_count_date`, the date of the most recent TMC at the signal's intersection taken under its current layout (null if none), and `layout_assumed`. `layout_assumed` is true when the intersection has no [layout history](#layout-history) and its latest TMC is no more than 5 years (`LAYOUT_ASSUMED_MAX_AGE_YEARS`) before the newest count date in the data; milestone 3 confirms those layouts against current imagery. [`docs/queries/screening.sql`](queries/screening.sql) lists the Study Area full traffic signals (control mode not `PA%`) that pass the data conditions: a TMC under the current layout or `layout_assumed`, and TransSuite (`adaptive` false). Run it from the repo root after a build:

```bash
uv run --project python python -c "import duckdb; duckdb.sql(open('docs/queries/screening.sql').read()).show(max_rows=10000)"
```

[Traffic Signal Timing](https://open.toronto.ca/dataset/traffic-signal-timing/) says it is refreshed daily with the phasing and intervals of the past 7 days at about 2,300 TransSuite signals. In fact the feed is frozen ([ADR-0014](adr/0014-signal-timing-source.md)): its one ZIP has been unchanged since 2026-09-04 and holds 66,912 phase status events from a single day, 2024-06-20, for 851 signals, with no cycle lengths, splits or offsets. It can't tell a modelled signal from an unmodelled one, so screening doesn't use it.

`traffic-sim fetch` still downloads the ZIP (resource `02c90a3a-d754-4023-a283-ed5687e87f1f`) on every run, in case the City fixes it. It saves a new snapshot to `/data/raw/traffic-signal-timing/<date>/traffic-signals-timing.zip` only when the file's SHA-256 differs from the latest snapshot, and never overwrites one. Every check is appended to `/data/raw/traffic-signal-timing/checks.csv` (`checked_on,sha256,result`, where result is `saved`, `unchanged` or `kept_existing`), so missed days show up as gaps. `traffic-sim build` stages every snapshot as `staged/phase_events.parquet`: PX number (the feed's `TCS`), phase, status text, event time (UTC), event date (Toronto) and snapshot date.

To archive daily without remembering to, register a Windows scheduled task once, from PowerShell in the repo's `python/` folder after `uv sync`. It runs the `traffic-sim` command that `uv sync` installs in `.venv`, so it doesn't need `uv` on the task's PATH. `-StartWhenAvailable` runs a missed day's check as soon as the computer is next on:

```powershell
$action = New-ScheduledTaskAction -Execute "$PWD\.venv\Scripts\traffic-sim.exe" -Argument "fetch" -WorkingDirectory $PWD
$trigger = New-ScheduledTaskTrigger -Daily -At 9am
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable
Register-ScheduledTask -TaskName "traffic-sim fetch" -Action $action -Trigger $trigger -Settings $settings
```

A plain `fetch` skips the other sources once downloaded, so the daily run only checks the timing feed and looks for new TMC decade files.

Most key junctions on the old corridor are semi-actuated:

- Eglinton/Allen is `SA1` at the south junction and `SAV` at the north junction.
- Bathurst/Eglinton, the St Clair junctions and Dufferin/Bloor are `SA1`.
- Dufferin/Eglinton and Bathurst/Bloor are fixed time (`FT`).

From the data dictionary: SAV is semi-actuated with presence loops, vehicle extensions and no pedestrian buttons; SA2 is semi-actuated with pedestrian push buttons; FXT or FT is fixed time. The Baseline Controller uses SUMO's actuated control for actuated signals (ADR-0009). Signals listed as actuated also show where loop detectors exist, which defines the lowest Sensing Level.

## Layout history

Toronto Open Data has no usable record of past construction or lane changes (checked 2026-12-04), so nothing is fetched or staged as a seed:

| Dataset | What it holds | Why it isn't a seed |
|---|---|---|
| [Road Restrictions](https://open.toronto.ca/dataset/road-restrictions/) | A real-time feed of current closures and restrictions. | No history is kept. |
| [Capital Project Pipeline](https://open.toronto.ca/dataset/capital-project-pipeline/) | Upcoming capital projects for procurement. | Forward-looking only. |
| [Cycling Network](https://open.toronto.ca/dataset/cycling-network/) | 1,581 bikeway segments with `INSTALLED` and `UPGRADED` years (1976 to 2025). | Years only, no dates, and nothing says whether a traffic lane was removed. |

The layout history is therefore entered by hand in [`python/src/traffic_sim/reference/layout_history.yaml`](../python/src/traffic_sim/reference/layout_history.yaml), in the format set by [ADR-0013](adr/0013-layout-history-format.md). Each event cites its sources with an accessed date. City and Metrolinx documents are preferred over news. Centreline intersection IDs come from the staged Intersection File.

It currently holds:

- Eglinton Crosstown construction along Eglinton Ave from Mount Dennis (Weston Rd) to the Don Valley Parkway, 2011-11-09 to 2026-02-08. This is one envelope for the whole corridor, from groundbreaking to the line's opening, because per-station dates aren't published in one place. West of Keele St the line runs in tunnel to a portal near Black Creek, then on an elevated structure north of Eglinton over Black Creek Dr into Mount Dennis station; it doesn't run on Eglinton's surface there.
- Crosstown layout changes: the at-grade section from Brentcliffe Rd east and a surface restoration of Eglinton Ave, both dated at the line's opening, the Eglinton / Allen Rd ramps (2023-06-01), and Eglinton / Keelesdale Rd, turned from right-in/right-out into a full-moves signal for Mount Dennis station (dated at the line's opening, since its activation date isn't published). The surface restoration is a conservative envelope, so counts from before the construction aren't taken to describe today's road; west of Keele St it also covers Eglinton's relocation south of the elevated structure east of Black Creek Dr, which has no published completion date.
- The Bloor St W cycle tracks west of Shaw St: the Bloor West Bikeway Extension from Shaw St to Runnymede Rd (installed from 2020-08-04, "in 2020", so construction to the end of 2020 under the year-only rule; layout change 2021-01-01) and phase 1 of the Bloor Street West Complete Street Extension from Runnymede Rd to the Humber River (2023-08-21 to December 2023; layout change 2024-01-01). Both took a traffic lane each way. Bloor / Keele / Parkside itself is left out because its signal upgrade was activated in "early 2021", with no month given.
- The eglintonTOday cycle tracks from Chaplin Cres to Avenue Rd (fall 2024) and the Yonge St ActiveTO Midtown cycle tracks (July 2021). Their sources give only a month or season, so each has a construction period covering that whole window and a layout change the day after (see the file's header).
- The King Street Transit Priority Corridor from Bathurst St to Jarvis St (2017-11-12). Counts at intersections with no events get `layout_history_known = false`.

## Travel times

[Travel Times – Bluetooth](https://open.toronto.ca/dataset/travel-times-bluetooth/) (`61321d76-a02f-459f-bcc9-d4c4d9b86395`) has 5-minute travel times on 60 routes, but only for 2014 to 2017, and the program has been dormant since 2019. Those years fall during Eglinton Crosstown construction, so they're a poor match for current conditions. No current public travel-time source was found.

Travel-time validation is optional under ADR-0008 (see [validation.md](validation.md)). Options, if wanted:

| Option | Cost | Notes |
|---|---|---|
| Floating-car GPS runs | Free, high effort | Raw GPS traces can be published. One driver and vehicle limits the variability captured. |
| Google Maps Platform (Routes API) | Likely free within monthly limits for a few routes | Private sanity check only. Google's terms restrict storing, caching and republishing results, so they're never committed, published or used for training. Free limits and terms need checking before use. |
| Ask the City or file an FOI | Free, weeks of waiting | The City may run an unpublished successor to the Bluetooth program, or have Crosstown before/after studies. |
| Commercial probe data (TomTom, HERE, INRIX) | Expensive | Licences forbid redistribution. |
| TTC GTFS-Realtime vehicle positions | Free | Weak proxy for car travel times. |

## Volume Model examples

`traffic-sim examples` reads the marts and the staged Centreline segments and writes `/data/marts/examples.parquet`: one row per count, approach, movement and clock hour from `turning_volumes_hourly`, with motor-vehicle `volume` as the label. Rows are dropped, in this order, when the count has no Centreline intersection, the hour is only partly counted, the count fell in a Construction Period, or a layout change came after it (`current_layout` false); counts with unknown layout history are kept. The rows dropped by each filter are printed and saved in `examples_dropped.csv`. On the 2026-12-04 build, 2,719,128 of 3,620,700 hourly rows became examples.

Columns: `count_id`, `count_date`, `centreline_intersection_id`, `in_study_area`; when: `hour`, `day_of_week` (ISO, Monday 1), `month`, `year`, `is_peak` (a weekday hour starting 07:00 to 09:00 or 16:00 to 18:00), `is_holiday` and `is_school_day` (see Calendar below); what: `approach`, `movement`; where: `highest_road_class` and `lowest_road_class` (the biggest and smallest roads meeting there, ranked by Centreline feature code; only road codes 2011xx to 2018xx count as legs), `leg_count`, `road_class_group` (`arterial` if an expressway or arterial meets there, else `collector` if a collector does, else `local`), `signal_system` and `control_mode` (of the intersection's full traffic signal, null if none), `is_signalized` (a full traffic signal with a non-null `signal_system`; false if none), `longitude`, `latitude`; history: `years_since_last_count` (days since the intersection's previous TMC on an earlier date, any TMC, over 365.25; null if none) and `layout_history_known`; network (issue #20, built in `traffic_sim/network_features.py`): `street_neighbour_volume` and `street_neighbour_km` (walking out of the example's approach leg along that street's name, the nearest counted intersection with a count of the same hour dated before the example, not in the split file's location test or validation sets; its vehicles departing back towards the example that hour, from its latest such count, and the walk's length; null if none within 2 km), `last_volume` and `years_since_last_volume` (the same intersection, approach, movement and hour on the latest earlier count there in the same Layout Period and not during a Construction Period, and how long before; null at the split file's location test intersections, which must look never counted; training blanks it at validation intersections in model selection only, since the refit for the test sets learns from their counts), `rapid_transit_km` (straight-line distance to the nearest subway or LRT station open on the count date, from `marts/rapid_transit_stations.parquet`), `through_route_km` and `crossing_route_km` (the longest and second-longest strokes through the intersection: surface road segments joined where they continue at up to 45 degrees from straight, whatever their names, across jogs of under 80 m; a road end left unpaired merges into the stroke of the straightest other end within 60 degrees, adding that stroke's length to its own; known through movements the geometry gets wrong are forced from [`reference/continuations.yaml`](../python/src/traffic_sim/reference/continuations.yaml), each with its source), and `betweenness` (length-weighted betweenness centrality on the surface road network, from 1,000 seeded sources); the features' sources, for the leak audit (`scripts/leak_audit.py`; never features): `street_neighbour_id`, `street_neighbour_count_date` and `last_volume_count_date`; then `volume` and `provenance`. Road classes and signals come from today's Centreline and signals list, so they describe the current intersection, not the one counted.

Turn restrictions (issue #30, built in `traffic_sim/turn_restrictions.py`): `turn_banned` is true when one of today's OpenStreetMap turn-restriction relations at the intersection bans the movement in the count's hour, false when none names the movement, and null when one does but isn't known before the count date (or its time rule can't be read). The relation's approach is the compass side its `from` way leaves the via node on; its movements come from its type (`no_left_turn` bans the left turn, `only_straight_on` the left and right turns; U-turns aren't TMC movements). Time-limited bans read `restriction:conditional` (days, hours and month ranges such as `Mo-Fr 07:00-09:00,16:00-18:00`); a ban covers an hour if it covers any part of it. A relation is known from `tags_since` in `staged/osm_first_seen.parquet` (the January 1 snapshot from which its tags have been as today), or from the latest recorded layout change at the intersection on or before that date if there is one; with no snapshots it is known only from the extract's date. Sources, for the leak audit: `turn_restriction_id` and `turn_restriction_known_from`. "No right turn on red" rules (`restriction=no_right_turn_on_red`, or `restriction:on_red=no_right_turn`, each with its `:conditional` form) don't ban the turn, so they're not in `turn_banned` but in a separate flag on right movements only, `right_on_red_banned`: true when a rule known before the count covers the hour, false when none names the movement, null when one does but isn't known yet; dated and time-limited exactly as `turn_banned`, with sources `right_on_red_restriction_id` and `right_on_red_restriction_known_from`. Two flags describe the relation that decides a true `turn_banned` (null where `turn_banned` is null, false where it is false): `turn_banned_via_slip_lane`, its `from` or `to` way is a slip lane or ramp (`highway` `*_link`, `service` or `motorway`), so the counted movement may still be made by the slip lane; and `turn_banned_at_divided_road`, a heuristic never checked on the ground: its `from` and `to` ways have the same name, or a one-way `from` or `to` way has a same-named one-way way (not a `*_link`) within 40 m of the via node but more than 3 m from it (a second carriageway), or its Centreline intersection has restriction relations at more than one via node. Both can be true. Both bans stay in `turn_banned`. On the 2026-12-09 examples (2,689,512 rows): `right_on_red_banned` is true on 100 rows, null on 336, false on the rest; `turn_banned_via_slip_lane` is true on 1,876 and `turn_banned_at_divided_road` on 7,331, both null on `turn_banned`'s 43,565 null rows ([write-up](results/milestone-2-turn-restrictions.md#no-right-on-red-slip-lanes-and-divided-roads)). `scripts/restriction_diagnostic.py` compares today's bans and one-ways with past counts by year.

Turn graph (issue #32, built in `traffic_sim/turn_graph.py`): the graph's nodes are surface road segments in each direction today's Centreline one-way code allows, and its edges the turns between them at each intersection, less U-turns and all-day turn restrictions (time-limited ones are left in). `onward_route_km` is the length of the road the movement continues onto, in its direction of travel: from the exit leg, it follows the strokes' pairing (as for `through_route_km`, continuations file included) where that turn is allowed, otherwise the straightest allowed turn within 60 degrees, until none is left; null if the exit leg is one-way towards the intersection. `movement_betweenness` and `movement_betweenness_time` are the share of shortest routes, by distance and by travel time, between directed segments that make the movement's turn, from 500 seeded source segments; 0 where the graph has no such turn. Travel time takes each segment's OpenStreetMap `maxspeed` (of its matched way; `mph` converted), else the default for its road class in [`reference/speed_defaults_by_road_class.csv`](../python/src/traffic_sim/reference/speed_defaults_by_road_class.csv). Restrictions are dated as for `turn_banned`, rounded up to a January 1: a count uses the graph of every restriction known before its date, and `turn_graph_known_from` (for the leak audit; never a feature) is that graph's latest date, null for the graph with none.

TTC frequency (issue #46): `ttc_surface_trips` and its source `ttc_timetable_date`; see [TTC timetables](#ttc-timetables).

The through-route features use today's Centreline for every count; the network is close to static over the count history, but a large rebuild can change connectivity. `examples --split` names the split file (default the frozen `reference/split.yaml`); without one the neighbour and last-volume columns are null, so the first split can still be drawn from the examples.

### Lanes and curb parking

Issue #31 (group 1 on #25), built in `traffic_sim/lanes.py`. An approach's leg is the Centreline road segment leaving the intersection on that side; its OpenStreetMap road is the one `build` matched to it. Columns: `approach_lanes` (lanes running towards the intersection: `lanes:forward` or `lanes:backward`, else half of `lanes` less centre turn lanes; all of `lanes` on a one-way road towards it, 0 away from it), `through_lanes`, `left_turn_lanes` and `right_turn_lanes` (from the direction's `turn:lanes`; an unmarked lane is through; null without the tag), and `effective_lanes` by hour: curb parking on the right-hand curb takes a lane, except during no-stopping hours on weekdays that aren't public holidays (an hour counts if its middle falls in the period), never below 1. It's always filled. `lanes_source` (`osm` or `default`) and `parking_source` (`osm`, `bylaw` or `default`) record which applied, and aren't features.

Curb parking comes from, in order: the road's OSM `parking:*` tags on that curb (weekday `no_stopping` conditions only); the researched rush-hour rules in [`reference/rush_hour_no_stopping.csv`](../python/src/traffic_sim/reference/rush_hour_no_stopping.csv), where unsigned curbs allow parking (Toronto Municipal Code Chapter 950, § 950-400D(5)); and the defaults in [`reference/lane_defaults_by_road_class.csv`](../python/src/traffic_sim/reference/lane_defaults_by_road_class.csv), which also give the lanes where OSM has none. The defaults are assumptions Henry confirmed on 2026-12-14.

The rush-hour file holds 189 Study Area entries of Chapter 950, Schedule XIV (No Stopping, § 950-1313; consolidation current to 2026-02-04, accessed 2026-12-08): unrepealed weekday entries between two named streets whose hours fall within the by-law's rush hour period (6:00 to 10:00 a.m. and 3:00 to 7:00 p.m., § 950-101B.1). Each row quotes its entry and amending by-law. A rule covers a leg on its street, on its side, whose middle lies between its two limit intersections. Entries outside the Study Area, or whose street or limit names didn't resolve to the Centreline, are left out (133). As the by-law says, the rules don't apply on public holidays (`is_holiday`, below). The lanes and rules are today's; counts before a recorded layout change never become examples, and the leak audit checks it.

### Calendar

`is_holiday` marks Ontario's public holidays under the [Employment Standards Act, 2000](https://www.ontario.ca/document/your-guide-employment-standards-act-0/public-holidays), computed from their rules in `traffic_sim/examples/calendar.py` (no library): New Year's Day, Family Day (third Monday of February, from 2008), Good Friday, Victoria Day, Canada Day, Labour Day, Thanksgiving, Christmas and Boxing Day. A fixed-date holiday on a weekend is also marked on the next weekday that isn't a holiday (the day most employers give). The Civic Holiday and Easter Monday aren't public holidays and aren't marked.

`is_school_day` comes from [`python/src/traffic_sim/reference/school_calendar.csv`](../python/src/traffic_sim/reference/school_calendar.csv): one row per Toronto District School Board school year (`first_day` and `last_day` of classes for elementary students, the winter break, the March break, its `source` and a `note`), sourced from TDSB's calendar pages and PDFs as archived by the Wayback Machine. A count date is a school day if it's a weekday from the first to the last day, outside both breaks, and not Labour Day, Thanksgiving, Family Day, Good Friday, Easter Monday or Victoria Day. Dates outside every school year on file are null: the file starts with 2000-2001, the earliest TDSB year found online. COVID-19 closures to in-person classes come from [`reference/school_closures.csv`](../python/src/traffic_sim/reference/school_closures.csv) (2020-03-14 to 2020-06-25, 2021-01-04 to 2021-02-15, 2021-04-07 to 2021-06-29 and 2022-01-03 to 2022-01-14, each with its sources; Henry's decision, 2026-12-10): days inside them aren't school days. PA days and one-off closures (2003-04-17) aren't in either file.

### Rapid transit stations

`traffic-sim fetch` downloads Toronto Open Data's [TTC Routes and Schedules](https://open.toronto.ca/dataset/ttc-routes-and-schedules/) GTFS (resource `cfb6b2b8-6191-41e3-bda1-b175c51148cb`, `opendata_ttc_schedules.zip`), and `traffic-sim build` writes `marts/rapid_transit_stations.parquet` (`line`, `station`, `longitude`, `latitude`, `opened`, `closed`, `provenance`): the stops called at by trips on the routes named `Line ...` (Lines 1, 2, 4, 5 and 6), one row per line and station, with the station's platforms averaged. Station names drop the platform part of the stop name (`Bloor Station - Northbound Platform` becomes `Bloor`).

The dates are in [`python/src/traffic_sim/reference/rapid_transit_station_dates.csv`](../python/src/traffic_sim/reference/rapid_transit_station_dates.csv) (`line, station, opened, closed, longitude, latitude, source`), each row with its source and accessed date. A station not in it, or with a blank date, was open before the first TMC in 1984, or is still open. Locations are given only for Line 3 Scarborough, which closed on 2023-07-24 and isn't in the GTFS; its five stations other than Kennedy come from their Wikipedia pages. The dates (Wikipedia, accessed 2026-12-05) are: Line 3 1985-03-24 to 2023-07-24; North York Centre 1987-06-18; Sheppard West (as Downsview) 1996-03-30; Line 4 2002-11-22 (a cited TTC flyer says the 24th); the Vaughan extension 2017-12-17; Line 6 2025-12-07; Line 5 2026-02-08, the start of its phased opening, for every station. A dated station the GTFS doesn't have, and that has no location in the file, fails the build, so a renamed station can't lose its dates silently. On the 2026-12-08 GTFS the list reproduces the earlier hand-derived file's 117 GTFS stations, at the same locations to within 0.1 m.

### TTC timetables

Issue #46 (spec #40), built in `traffic_sim/ttc_timetables.py` and `traffic_sim/examples/ttc_frequency.py`. `traffic-sim fetch` downloads each archived TTC GTFS listed in [`python/src/traffic_sim/reference/ttc_gtfs_archive.csv`](../python/src/traffic_sim/reference/ttc_gtfs_archive.csv) (`filename, url, archive, archived_on, source`) to `raw/ttc-gtfs-archive/<download date>/`, once: an archived copy never changes, so it isn't fetched again even with `--force`. A download that fails or isn't a whole GTFS zip isn't saved, and the next `fetch` retries it. The list (made 2026-12-14 from the Wayback Machine's CDX API) has:

- GTFS Data Exchange, 97 files, January 2009 to April 2016, downloaded from its S3 bucket (`gtfs.s3.amazonaws.com`), which can't be listed, so the names come from the Wayback Machine's captures of them.
- The Wayback Machine's captures of the City's download URLs, 2015 to 2026 (`wayback-city_*`). The old URL (`opendata.toronto.ca/TTC/routes/...`) stopped updating in 2020: its captures from June 2021 to July 2024 are the October 2020 timetable.
- TransitFeeds (feed `ttc/33`) through the Wayback Machine, only its 10 versions from March to October 2020. Its 2019 captures of the 2013 to 2019 versions are cut off at 1 MB and aren't usable.

Transitland, which has 2021 to 2023, needs an API key and isn't used (user story 29).

`traffic-sim build` writes `marts/ttc_timetables.parquet` (`timetable_date`, `file`, `weekday_sample`, `saturday_sample`, `sunday_sample`, `provenance`) and `marts/ttc_trips.parquet` (`timetable_date`, `centreline_intersection_id`, `day_type`, `hour`, `trips`, `provenance`) from every archived copy and every download of today's City feed. A timetable is dated by its `calendar.txt`'s first day (the board period's start); of several copies with the same date, the one archived last (the date in its file name, else its download date) is used. Each service day type (weekday, Saturday, and Sunday, which holidays also run) is sampled on one day: the first Wednesday, Saturday or Sunday from the calendar's second day that isn't an Ontario public holiday. A sample day's services are those its `calendar.txt` runs that day, plus `calendar_dates.txt` additions, less its removals; a stop time of 24:00 or later belongs to the next day. `trips` counts the distinct trips calling at any stop within 100 m (straight line) of a counted intersection in the clock hour of their departure time, on bus and streetcar routes only: route type 3 or 0, less the subway and LRT lines, which are named (`Line 5 Eglinton` and `Line 6 Finch West` are route type 0, as was 2012's Scarborough RT). A trip calling at two near stops counts once. Pickup and drop-off flags are ignored: before 2019 the TTC marked many ordinary stops, most first stops among them, as neither, so the flags don't mean the same thing across years.

In the examples, `ttc_surface_trips` is the count's intersection and clock hour from the newest timetable dated on or before the count, on the count's service day type, if that timetable is under a year old; 0 if no trips are near. It's blank before the first timetable (2008), when the newest is a year old or more (mid-2017 to mid-2019, for example), and for every count from 2021 to 2023: the October 2020 timetable is under a year old for counts until October 2021, but spec #40 leaves those years blank. `ttc_timetable_date` (not a feature) records the timetable used, for the leak audit.

## Volume Model predictions and metrics

`traffic-sim evaluate PREDICTIONS` reads a predictions table (Parquet, one row per test example, any number of models) and writes `metrics.parquet` beside it (or to `--out`). Both are derived from the TMCs and live under `/data`, never in the repo.

Predictions table columns: `model`, `test_set`, `volume` (the label, vehicles in the hour), `q10`, `q50`, `q90` (10th, 50th and 90th percentile predictions; `q50` is the point prediction), and the slice columns `never_counted` (boolean), `road_class_group` (text, such as `arterial` or `local`), `years_since_last_count` (null when never counted), `is_peak` (boolean) and `is_signalized` (boolean, from the examples). A missing column fails the command.

Metrics table columns: `model`, `test_set`, `slice`, `slice_value`, `n`, `mae` (vehicles per hour), `geh_under_5_share` and `band_coverage` (share of rows with q10 ≤ volume ≤ q90). GEH is computed on `q50` against `volume` as in [validation.md](validation.md), taken as 0 when both are 0, with a negative prediction treated as 0. Slices: `all`, `never_counted`, `road_class_group`, `years_since_last_count` (bucketed never counted, 0–3, 3–6, 6–11, 11+ years, lower bound inclusive), `peak` and `headline` (D6 on #13: `true` is signalized intersections at weekday peak hours, the headline number; the test sets are Study Area only).

## Midblock speeds and volumes

[Traffic Volumes – Midblock Vehicle Speed, Volume and Classification Counts](https://open.toronto.ca/dataset/traffic-volumes-midblock-vehicle-speed-volume-and-classification-counts/) (`7a0ac637-43da-4e42-a79c-6d8279e21d85`) has continuous counts of 24 to 168 hours since 1993. They're point measurements, useful as spot checks on simulated link speeds and as possible Volume Model features. Coverage is unchecked.

## Queue observations

No queue dataset exists on Toronto Open Data (searched 2026-07-06). Video or City traffic-camera images are the optional fallback.

## Not in scope

TTC ridership, census and Transportation Tomorrow Survey data are outside the current milestones; the TTC GTFS gives the station list and, with its archived copies, the [TTC timetables](#ttc-timetables) feature.
