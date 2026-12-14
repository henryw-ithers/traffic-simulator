# Turn restrictions: feature, dating and zero-count diagnostic

**Date:** 2026-12-09
**Issue:** [#30](https://github.com/henryw-ithers/traffic-simulator/issues/30) (milestone 2 part 2a group 2, spec [#25](https://github.com/henryw-ithers/traffic-simulator/issues/25))
**Sources:** Geofabrik Ontario extract downloaded 2026-12-08 (data timestamp 2026-12-07), Geofabrik's January 1 snapshots of Ontario for 2014 to 2026 downloaded 2026-12-09 ([ADR-0016](../adr/0016-openstreetmap-acquisition.md) amendment 2), Toronto Centreline and TMCs as downloaded for milestone 1. OpenStreetMap data © OpenStreetMap contributors, ODbL 1.0.

## What the feature is

`turn_banned` says whether a movement could legally be made in the counted hour, from today's OpenStreetMap turn-restriction relations (how the columns are built is in [data-sources.md](../data-sources.md#volume-model-examples)):

- **true:** a restriction known before the count bans this movement in this hour.
- **false:** no restriction names this movement, or a time-limited one doesn't cover this hour.
- **null (unknown):** a restriction names it but isn't known yet on the count date.

A restriction is known from the January 1 snapshot from which its tags have been as they are today. A restriction first seen in the snapshot of January 1, Y+1 was mapped some time in year Y; the feature only uses it from January 1, Y+1, so no count is given a restriction mapped after it. A restriction already in the 2014 snapshot is "before 2014": counts before 2014 see it as unknown. Where the layout history records a layout change at the intersection on or before that date, the restriction is taken to date from the latest such change (spec #25, user story 14).

## Coverage in the examples

Of 2,689,512 examples (all rows, before the split):

| `turn_banned` | Rows | Intersections | Share of rows at or under 5 vehicles an hour | Median volume |
|---|---:|---:|---:|---:|
| true | 22,377 | 462 | 62.0% | 3 |
| null (restriction not yet known) | 43,565 | 500 | 39.5% | 13 |
| false, where a time-limited ban is outside its hours | 7,889 | | 9.6% | 26 |
| false, no restriction names the movement | 2,615,681 | 6,087 | 27.8% (all false rows) | 37 (all false rows) |

- 2,329 restriction relations are staged; 1,848 are joined to a Centreline intersection. 1,591 of those give a TMC approach and at least one banned movement (1,666 relation movements). Of their 96 distinct time rules, 2 can't be read, and those movements are unknown at every hour. U-turn bans, "no right turn on red" rules (in their own column, below), relations with a via way and ones whose `from` way runs through the via node (so its direction is ambiguous) are left out.
- Dating, from `osm_first_seen`: of the restrictions in today's map, 171 date from the 2014 snapshot ("before 2014"), 856 from 2017 and 360 from 2018 (a lot of Toronto's restrictions were mapped in 2016 and 2017), and 373 only from the 2026 snapshot or today's extract.
- Before the snapshots were staged, nearly every restriction was unknown for every count (66,383 null rows, 6,125 true). The snapshots move 16,252 rows from unknown to banned.

## No right on red, slip lanes and divided roads

Three more columns, added 2026-12-09 on Henry's decision. None of them changes `turn_banned`: its counts above are the same.

**`right_on_red_banned`** says whether a "no right turn on red" rule covers the right turn. Such a rule doesn't ban the turn (it stays legal on green), so it was left out of `turn_banned`; it is now a separate flag instead of being skipped. It is read from `restriction=no_right_turn_on_red`, from `restriction:on_red=no_right_turn` and from their `:conditional` forms, and is dated and time-limited exactly as `turn_banned`. Only right movements can be true or null.

- Toronto's map has 10 such relations: 6 tagged `restriction=no_right_turn_on_red`, 3 tagged `restriction:on_red=no_right_turn`, and 1 with `restriction:conditional=no_right_turn_on_red @ (Mo-Fr 16:00-18:00)`. 8 give an approach. The other 2 don't: one isn't joined to a Centreline intersection, and the staged Yorkdale Rd relation (15567053) has no `from` way.
- 7 of the 8 are at counted intersections.

| `right_on_red_banned` | Rows | Intersections | Share of rows at or under 5 vehicles an hour | Median volume |
|---|---:|---:|---:|---:|
| true | 100 | 5 | 21.0% | 20.5 |
| null (rule not yet known) | 336 | 4 | 8.3% | 186.5 |
| false | 2,689,076 | 6,087 | 28.3% | 35 |

26 of the false rows are at the time-limited rule outside its hours. The true rows are as busy as ordinary right turns, as expected: the turn is still made on green.

**`turn_banned_via_slip_lane`** and **`turn_banned_at_divided_road`** describe the relation that decides a true `turn_banned`. They are null where `turn_banned` is null and false where it is false, and both can be true. Both bans stay in `turn_banned`. The flags mark the two patterns the diagnostic below finds behind most busy "banned" movements:

- **via slip lane:** the relation's `from` or `to` way is a slip lane or ramp (`highway` `*_link`, `service` or `motorway`). The counted movement can still be made by the slip lane.
- **at divided road:** a heuristic, never checked on the ground. Any of:
  - the `from` and `to` ways have the same name;
  - a one-way `from` or `to` way has a same-named one-way way (not a `*_link`) within 40 m of the via node but more than 3 m from it (a second carriageway);
  - the Centreline intersection has restriction relations at more than one via node.

| Flag | True rows | Intersections | Share of true rows at or under 5 | Median volume | Relations flagged (left / right / through) |
|---|---:|---:|---:|---:|---|
| `turn_banned_via_slip_lane` | 1,876 | 55 | 53.1% | 4 | 276 (202 / 57 / 37) |
| `turn_banned_at_divided_road` | 7,331 | 139 | 54.0% | 3 | 391 (230 / 123 / 70) |

- 888 rows have both flags true, from 99 relations flagged both ways.
- Null rows for each are the 43,565 null `turn_banned` rows. The rest are false.
- "Relations flagged" counts every relation in `restricted_movements`, counted or not.
- The investigation of banned right turns that the flags come from gives the same counts. Since 2015 it finds banned right-turn rows at 25 slip-lane relations (576 rows) and 77 divided-road relations (2,246 rows). With its priority order (notes, then time rules, then slip lanes, then divided roads) it finds 19 and 46 relations, and 448 and 1,588 rows.

## Zero-count diagnostic by year

`scripts/restriction_diagnostic.py` (run 2026-12-09) applies today's map to every count year, with no dating: a movement banned by today's restrictions in its hour, or a wrong-way movement by today's Centreline one-way codes, should count about zero. The table gives example rows, the share at exactly zero and at 5 vehicles an hour or fewer, and the mean volume.

| Year | Banned rows | Zero | ≤ 5 | Mean | Wrong-way rows | Zero | ≤ 5 | Mean |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1984 | 1,233 | 0.38 | 0.55 | 27.3 | 1,015 | 0.93 | 0.94 | 12.4 |
| 1985 | 1,195 | 0.35 | 0.52 | 41.7 | 1,148 | 0.87 | 0.89 | 21.3 |
| 1986 | 1,265 | 0.37 | 0.54 | 49.4 | 945 | 0.81 | 0.83 | 66.3 |
| 1987 | 597 | 0.25 | 0.41 | 71.5 | 609 | 0.74 | 0.76 | 23.8 |
| 1988 | 95 | 0.12 | 0.17 | 107.1 | 120 | 0.48 | 0.48 | 318.8 |
| 1989 | 1,466 | 0.32 | 0.54 | 44.0 | 1,148 | 0.86 | 0.88 | 31.6 |
| 1990 | 1,046 | 0.37 | 0.62 | 33.1 | 961 | 0.92 | 0.93 | 20.3 |
| 1991 | 1,063 | 0.34 | 0.51 | 45.6 | 1,051 | 0.82 | 0.83 | 26.7 |
| 1992 | 389 | 0.28 | 0.41 | 57.0 | 1,048 | 0.63 | 0.65 | 65.4 |
| 1993 | 398 | 0.23 | 0.38 | 74.3 | 728 | 0.82 | 0.85 | 20.0 |
| 1994 | 685 | 0.34 | 0.51 | 63.4 | 845 | 0.74 | 0.75 | 87.2 |
| 1995 | 855 | 0.24 | 0.44 | 64.9 | 1,258 | 0.62 | 0.66 | 103.5 |
| 1996 | 983 | 0.25 | 0.47 | 71.2 | 1,558 | 0.78 | 0.80 | 52.3 |
| 1997 | 726 | 0.26 | 0.49 | 76.2 | 1,221 | 0.62 | 0.65 | 80.0 |
| 1998 | 664 | 0.37 | 0.51 | 77.8 | 1,339 | 0.75 | 0.76 | 81.6 |
| 1999 | 806 | 0.39 | 0.52 | 63.4 | 2,347 | 0.78 | 0.80 | 33.4 |
| 2000 | 1,227 | 0.27 | 0.44 | 63.7 | 2,004 | 0.79 | 0.81 | 62.6 |
| 2001 | 1,031 | 0.28 | 0.46 | 67.0 | 3,167 | 0.71 | 0.76 | 58.2 |
| 2002 | 1,052 | 0.36 | 0.52 | 73.8 | 2,438 | 0.73 | 0.75 | 47.8 |
| 2003 | 1,219 | 0.27 | 0.48 | 45.2 | 3,827 | 0.81 | 0.84 | 24.7 |
| 2004 | 829 | 0.24 | 0.44 | 76.5 | 2,221 | 0.86 | 0.88 | 24.8 |
| 2005 | 996 | 0.27 | 0.46 | 71.5 | 3,532 | 0.77 | 0.80 | 38.9 |
| 2006 | 774 | 0.30 | 0.56 | 62.0 | 3,665 | 0.89 | 0.90 | 18.8 |
| 2007 | 1,104 | 0.36 | 0.59 | 61.5 | 3,091 | 0.86 | 0.89 | 21.2 |
| 2008 | 776 | 0.31 | 0.49 | 38.1 | 2,461 | 0.79 | 0.86 | 31.0 |
| 2009 | 1,277 | 0.26 | 0.46 | 57.9 | 2,976 | 0.72 | 0.73 | 64.9 |
| 2010 | 735 | 0.38 | 0.58 | 27.8 | 2,103 | 0.86 | 0.88 | 14.6 |
| 2011 | 979 | 0.39 | 0.58 | 49.7 | 1,563 | 0.82 | 0.86 | 22.1 |
| 2012 | 810 | 0.30 | 0.52 | 75.3 | 2,565 | 0.76 | 0.77 | 68.8 |
| 2013 | 608 | 0.30 | 0.48 | 68.0 | 1,752 | 0.79 | 0.81 | 35.3 |
| 2014 | 863 | 0.31 | 0.63 | 49.9 | 1,592 | 0.84 | 0.85 | 52.0 |
| 2015 | 986 | 0.22 | 0.50 | 44.8 | 2,604 | 0.86 | 0.90 | 14.3 |
| 2016 | 2,226 | 0.31 | 0.62 | 40.8 | 3,380 | 0.87 | 0.90 | 27.7 |
| 2017 | 792 | 0.25 | 0.53 | 38.4 | 2,160 | 0.85 | 0.89 | 9.8 |
| 2018 | 1,054 | 0.17 | 0.49 | 37.6 | 4,133 | 0.79 | 0.84 | 27.4 |
| 2019 | 1,548 | 0.26 | 0.60 | 30.2 | 3,326 | 0.79 | 0.82 | 12.0 |
| 2020 | 1,598 | 0.31 | 0.62 | 44.7 | 4,328 | 0.80 | 0.83 | 10.3 |
| 2021 | 2,548 | 0.31 | 0.59 | 28.4 | 5,985 | 0.89 | 0.91 | 8.6 |
| 2022 | 5,803 | 0.25 | 0.53 | 26.2 | 7,304 | 0.83 | 0.86 | 20.8 |
| 2023 | 1,669 | 0.35 | 0.59 | 42.9 | 5,028 | 0.78 | 0.90 | 4.5 |
| 2024 | 2,782 | 0.23 | 0.48 | 58.5 | 9,338 | 0.78 | 0.89 | 21.8 |
| 2025 | 5,779 | 0.22 | 0.55 | 33.9 | 11,153 | 0.78 | 0.90 | 25.5 |
| 2026 | 4,015 | 0.22 | 0.57 | 28.8 | 8,134 | 0.70 | 0.89 | 13.8 |

What it shows:

- **One-ways hold up well.** Since 2015, 82 to 91% of wrong-way rows count 5 or fewer vehicles an hour. Earlier years vary more (62 to 94%): streets have changed direction, and the examples keep pre-change counts wherever the layout history has no event.
- **Restrictions hold up only about half the time, even in recent years.** About 50 to 60% of banned rows are at 5 or fewer in every year since 2014. The share doesn't climb towards today, so most of the gap is not restrictions that changed: it is restrictions that don't mean what the TMC movement means. Two patterns dominate the restricted movements with the most traffic since 2015:
  - **Divided roads.** A relation between two carriageways of the same road, or at one of several OSM nodes where a divided road crosses another (Eglinton Ave W relation 7367257 bans right turns at one median crossing; the TMC's eastbound right turn, at 1,362 vehicles an hour, happens at the other).
  - **Slip lanes and ramps.** A relation that stops a turn at the main node because a `*_link` slip lane or ramp carries it (Lawrence Ave W onto a motorway ramp, relation 20377363; Weston Rd onto a `primary_link`, relation 6737202). Parkside Dr onto Lake Shore Blvd W (relation 4732516, both `primary`) may be the same pattern; not checked on the ground. The TMC still counts that turn.
- **Before mapping, counts were less often near zero:** 39.5% of unknown rows against 62% of banned ones. Some of that is restrictions that came in when they were mapped, which is why dating matters.
- The list of banned movements with the most traffic since 2015 (printed by the script) is the place to look for missing layout events and mapping errors.

## Comparison run

Two runs: `turn_banned` alone first, then with the three explanatory columns. Henry chose the divided-road test with all three conditions (same names, a same-named one-way within 40 m, several via nodes; 2026-12-09).

**First run, `turn_banned` alone.** [`lightgbm_part2a_turn_restrictions.yaml`](../../python/configs/ablation/lightgbm_part2a_turn_restrictions.yaml) was then the part 2a base plus `turn_banned`, with the base's learning rate (0.1), round cap (8,000) and early stopping. Validation only, median quantile (`--q50-only`), 2026-12-09, MLflow run 99396436, best iteration 3,344 (base 1,552). MAE is in vehicles per hour; GEH < 5 is the share of rows with a GEH statistic under 5.

| Validation rows | n | MAE | Base MAE | Change | GEH < 5 | Base GEH < 5 |
|---|---:|---:|---:|---:|---:|---:|
| Overall | 375,084 | 55.71 | 56.80 | −1.09 | 0.670 | 0.671 |
| Unseen intersections | 209,976 | 64.59 | 65.94 | −1.35 | 0.599 | 0.597 |
| 2024 rows, other intersections | 165,108 | 44.41 | 45.17 | −0.76 | 0.760 | 0.766 |

Under #25's single-group rule (lower validation MAE by at least 0.5, and unseen intersections no more than 0.5 worse) the group is kept. Run-to-run noise on validation MAE is about 0.6 vehicles an hour, so the 1.09 gain is less than twice the noise: probably real, but modest. The share of rows with GEH under 5 barely moves. The drop-one runs from the all-groups model (#25) are the better test of whether it adds anything beside the one-way and lane groups.

**Second run, with the three columns.** The same config plus `right_on_red_banned`, `turn_banned_via_slip_lane` and `turn_banned_at_divided_road`, otherwise unchanged. Validation only, `--q50-only`, 2026-12-09, MLflow run 8b9a7d50, best iteration 4,748.

| Validation rows | n | MAE | `turn_banned` alone | Change | Base MAE | GEH < 5 |
|---|---:|---:|---:|---:|---:|---:|
| Overall | 375,084 | 55.78 | 55.71 | +0.07 | 56.80 | 0.671 |
| Unseen intersections | 209,976 | 65.08 | 64.59 | +0.49 | 65.94 | 0.600 |
| 2024 rows, other intersections | 165,108 | 43.96 | 44.41 | −0.45 | 45.17 | 0.761 |

The three columns don't improve validation: overall MAE moves by 0.07, well inside the noise of about 0.6. The two halves move in opposite directions by about 0.5 each, also inside the noise. Against the base, the group with the columns still lowers overall MAE by 1.02 and unseen intersections by 0.86, so it still passes #25's single-group rule.

Permutation importance (how much validation MAE rises when one column's values are shuffled) agrees. The three columns score −0.21 to −0.22, the same as `layout_history_known` (−0.20). About −0.2 is this run's zero point, not a real effect. scikit-learn's `permutation_importance` scores the unshuffled model on all 375,084 validation rows but each shuffle on a 100,000-row sample (`max_samples`), so every column is offset by the gap between those two MAEs. A column the model doesn't use lands on the offset. The three columns add nothing measurable above it. The same offset is in every importance table written before 2026-12-10; fixed then, so later runs score the unshuffled model and the shuffles on the same sample. `turn_banned` scores 0.01, about 0.2 above that floor. The likely reason: the columns are true on few rows (100, 1,876 and 7,331 of 2.69 million), and `movement`, `approach` and the neighbour volumes already carry most of what they say.

## Known limits

- **Dates are accurate to the year**, and restrictions mapped before 2014 can't be dated more finely. Counts before 2014 see every restriction as unknown, unless a layout change dates it.
- **Restrictions removed before today aren't used**: the feature reads today's map, so a movement banned in 2015 and allowed now is "false" in 2015.
- **Divided roads and slip lanes** give false bans (above). They stay in `turn_banned`; `turn_banned_via_slip_lane` and `turn_banned_at_divided_road` mark them so the model can tell them apart. The divided-road test is a geometric guess (40 m, same names, several via nodes), never checked on the ground, so it misses some divided roads and may flag some that aren't.
- **A ban covers an hour if it covers any part of it**, so a 07:30 to 09:30 ban marks 07:00, 08:00 and 09:00 as banned. Holidays aren't exempted.
- **`turn_banned` and unknown values:** a null means "today's map restricts this movement, but not yet known". The model can learn that null at an older count still points to a restriction today.
