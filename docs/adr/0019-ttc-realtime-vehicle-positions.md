# ADR-0019: TTC real-time vehicle positions for streetcar validation

**Status:** Accepted (Henry, 2026-12-25); amendment 1 accepted (Henry, 2026-12-25)
**Date:** 2026-12-25
**Deciders:** Henry

## Context

Milestone 3's first Simulation Area is Dundas St from Chestnut St to Church St. The 505 Dundas streetcar runs through it in mixed traffic. Henry chose (milestone 3 planning, 2026-12-25) to validate the simulation against real 505 trip times from Chestnut to Church. The simulation's driver settings are fine-tuned on the PM peak and validated on the AM peak, and simulated stop dwell comes from off-peak trips.

The City's own data has no independent travel times here. The TTC publishes live vehicle positions as GTFS-Realtime at `https://bustime.ttc.ca/gtfsrt/vehicles` (listed on Toronto Open Data, [TTC GTFS-Realtime](https://open.toronto.ca/dataset/ttc-gtfs-realtime-gtfs-rt/), Open Government Licence – Toronto, which allows storage and reuse with attribution). There is no public archive: a day not saved is lost.

## Decision

### 1. What is saved

Every poll keeps the vehicle positions of route 505 only: vehicle ID, trip ID, route, latitude, longitude, bearing, the feed's timestamp for the position, the current stop and status when given, and the time of the poll. Other routes are dropped at collection, which keeps storage to a few megabytes a day.

### 2. How often and when

A collector polls about every 30 seconds from 06:00 to 20:00 every day, weekends and holidays included. It runs as one long process per day, started by Windows Task Scheduler on Henry's PC, and stops itself at 20:00. Each poll is logged with its outcome, so gaps (PC off, feed down) are visible and reported rather than hidden.

### 3. Where it goes

Rows are appended to one file per day under `data/raw/ttc-gtfs-realtime/<date>/` with the poll log beside it, like every other raw source ([ADR-0010](0010-data-platform.md)). Nothing is committed. A later `build` step stages them and tags each day as a school day or not and a holiday or not, with its hourly rain and snow from the weather data already in the pipeline. Validation uses dry, ordinary school weekdays; the rest is kept for separate checks.

### 4. Dependency

Decoding GTFS-Realtime needs `gtfs-realtime-bindings`, Google's published protobuf bindings for the format (Apache 2.0), added with `uv add`.

## Amendment 1: record all day

**Status:** Accepted (Henry, 2026-12-25)

**Context.** Section 2 stops at 20:00 because every planned check falls between 07:00 and 19:00: the AM peak, off-peak stop dwell and the PM peak. But the feed has no archive, so a later check can't get back an evening that wasn't recorded, and the 505 runs from about 05:00 until after 01:00. A full day is a few megabytes, so storage doesn't decide it.

**Decision.** Section 2 becomes: the collector polls about every 30 seconds all day, midnight to midnight in Toronto, every day. Task Scheduler starts it at 00:00. It stops itself at midnight; if an earlier day's run is somehow still going when the next one starts, the new run stops it. A day is a Toronto calendar day, so the days the clocks change are 23 and 25 hours long. Hours with no 505 cars are still polled and logged, with no positions. Sections 1, 3 and 4 are unchanged. The collector switched on Henry's go-ahead at 13:59 on 2026-12-25, so that day runs from 06:00 to midnight and every later day is whole.

## Options considered

| Option | Assessment |
|---|---|
| Henry's PC with Task Scheduler (chosen) | Free, simple, data lands in `data/raw/` like other sources. Collects only while the PC is on; gaps are logged. |
| Scheduled GitHub Actions | No machine needed, but its shortest schedule is every 5 minutes and often runs late, too coarse for stop-to-stop times; data can't be committed and artifacts expire. |
| Always-on device or small cloud server | Most reliable, but costs money or setup and is new infrastructure to maintain. |
| Save the whole feed | Keeps other routes for later Simulation Areas, but about a hundred times the storage for data nothing yet needs. |

## Consequences

- Validation evidence accumulates only while the PC is on. Gaps go in the write-up.
- Collection started in the holiday weeks of 2026-12; those days are tagged and excluded from validation.
- The October 2025 counts and winter streetcar trips are different seasons. Dry days only narrows the gap; the write-up names it.
- Moving to a reliable host later changes only where the collector runs, not what it saves.

## Action items

1. [x] Henry: review and accept or amend this ADR. Accepted 2026-12-25.
2. [x] Build the collector and its Task Scheduler entry, with a test on a recorded feed sample. `traffic-sim collect-ttc`, registered by `python/scripts/register_ttc_collector.ps1`, 2026-12-25.
3. [ ] Stage the saved positions with day tags.
