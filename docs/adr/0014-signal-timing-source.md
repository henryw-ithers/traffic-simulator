# ADR-0014: Signal timing source

**Status:** Accepted (Henry, 2026-12-04)
**Date:** 2026-12-04
**Deciders:** Henry
**Amends:** [ADR-0009](0009-simulator-sumo.md), sections 3 and 4

## Context

[ADR-0009](0009-simulator-sumo.md) planned to build the Baseline Controller from the City's Traffic Signal Timing dataset, and to require "timing in the City's timing dataset" before a signal could join a Simulation Area. The dataset page says it is refreshed daily and holds the phasing and intervals in effect over the past seven days at about 2,300 TransSuite signals.

The milestone 1 data work found otherwise. On 2026-12-04:

- The package was last refreshed on 2026-09-04. Its single ZIP (365,673 bytes, MD5 `a65a34b559087ae4874fa70146060ca4`) has not changed since.
- The file holds 66,912 phase status events from one day, 2024-06-20, 09:08 to 18:30 Toronto time, for 851 signals.
- It has no cycle lengths, splits or offsets, so no timing plan can be rebuilt from it.

Henry reported this to the Open Data team on 2026-12-04.

So "published timing" can only mean "logged events on 2024-06-20". That says nothing about whether a signal can be modelled, and the Baseline Controller needs a timing source from somewhere else.

The Traffic Signals Tabular dataset's `SIGNALSYSTEM` field gives each signal's control system directly: TransSuite (2,323), SCATS (216), SCOOT (14) or None (10). TransSuite signals run timing plans stored in their controllers, which can be written into SUMO programs. SCATS and SCOOT recalculate their timing every cycle with proprietary logic that cannot be reproduced.

## Decision

### 1. Simulation Area data rule

ADR-0009 section 4's timing condition is replaced. Every signal in a Simulation Area must have:

- a TMC under its current layout, or a count flagged `layout_assumed` (no layout history known, latest count no more than 5 years before the newest count in the data; see [ADR-0013](0013-layout-history-format.md) and issue #8);
- `SIGNALSYSTEM = TransSuite`, so it is not adaptive;
- a layout that OSM represents correctly, after hand-checking (unchanged).

The ordinary-geometry requirement for the first Simulation Area is unchanged.

### 2. Where the Baseline Controller's timing comes from

ADR-0009 section 3's source is replaced with a staged approach:

1. Milestone 3 starts on **Webster plans**: cycle length and green splits computed from TMC volumes with Webster's method. They are labelled "Webster plan" in code and results, never "Baseline Controller".
2. Once the Simulation Area signals are chosen, Henry requests the official timing sheets from the City and films each signal at the AM and PM peaks. Field timings become the Baseline Controller once entered. City sheets, if they arrive, confirm or replace them. The write-up states the source for each signal.
3. Results compare the Learned Controller with the Baseline Controller, and show the Webster plan as a second reference line.
4. SUMO's default guessed programs are never used as a controller in results.

Only the signals inside the Simulation Area need timing, for the peak periods the Experiments simulate. That's roughly 4 to 16 plans. The work is tracked in issue #10.

### 3. The timing feed in the pipeline

- The signals mart gets `adaptive` from `SIGNALSYSTEM`: true for SCATS and SCOOT, false for TransSuite, null for None.
- `timing_published` is not built.
- `fetch` keeps archiving the feed daily, but it saves a new dated snapshot only when the content hash changes, and it logs every check. If the City fixes the feed, its history starts accumulating from then on.
- `build` stages the 2024 log as a `phase_events` table, keyed by PX. The event date is kept separate from the snapshot date. Screening doesn't use it.

### 4. Coverage headline

The milestone 1 headline becomes "N of M Study Area signals have a TMC under their current layout and run on TransSuite". M is the full traffic signals in the Study Area. The number of signals that pass only through `layout_assumed` is shown alongside it.

## Options considered

| Option | Assessment |
|---|---|
| Keep "published timing" in the rule | Selects on whether a signal logged events on one day in 2024. Removes about two-thirds of TransSuite signals for no modelling reason. |
| Wait for the City to fix the feed | Blocks milestone 3 on something outside the project's control. |
| Infer timing from the 2024 log | 196 distinct timestamps over 9 hours is too sparse to recover cycles, and the data is two years old. |
| SUMO default programs as the baseline | Always available, but neither the City nor an engineer designed them, so beating them shows little. |
| City sheets plus field timing, with Webster plans meanwhile (chosen) | Milestone 3 never waits. The final comparison uses the City's real timing, and Webster shows how close the City's timing is to a textbook design. |

## Consequences

- ADR-0009 sections 3 and 4 point here. The rest of ADR-0009 stands.
- The glossary's Baseline Controller entry names its timing source.
- Issue #6 is rescoped as in section 3, issue #8 screens on the rule in section 1, and issue #9 leads with the headline in section 4.
- Field timing of actuated signals gives a range of observed greens, not controller settings. Where City sheets don't arrive, the limitations section says so.
- Platooning from signals just outside the Simulation Area isn't modelled. That goes in the limitations.

## Action items

1. [x] Henry: review and accept or amend this ADR. Accepted 2026-12-04.
2. [x] Rescope #6 and update #8 and #9 (done in the issue tracker, 2026-12-04).
3. [ ] Henry: request timing sheets and film the chosen signals (issue #10, milestone 3).
