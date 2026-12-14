# Milestone 2 part 2a: network and OpenStreetMap features

**Data downloaded:** Toronto Centreline, intersection file, signals and TMCs 2026-12-04; TTC GTFS 2026-12-08; Geofabrik Ontario extract 2026-12-08 and its yearly snapshots 2026-12-09. **Issues:** spec [#25](https://github.com/henryw-ithers/traffic-simulator/issues/25), feature groups #29 to #35, selection [#36](https://github.com/henryw-ithers/traffic-simulator/issues/36), tuning [#39](https://github.com/henryw-ithers/traffic-simulator/issues/39), final run [#37](https://github.com/henryw-ithers/traffic-simulator/issues/37). **Final runs:** [`configs/ablation/lightgbm_part2a_kept_sqrt.yaml`](../../python/configs/ablation/lightgbm_part2a_kept_sqrt.yaml) as MLflow run `ee4acfe8dc9843778cfdef9949b1a6d9` and [`configs/baseline_part2a.yaml`](../../python/configs/baseline_part2a.yaml) as `23d7ab240e214f0e81f35fbc6185a31c`, in the local store `data/mlflow/`, both at commit 8b1718e. Every number on this page comes from those runs, part 1's final runs, or the logs named beside it. OpenStreetMap data © OpenStreetMap contributors, ODbL 1.0.

## Headline

**At signalized Study Area intersections it never saw, in weekday peak hours, part 2a's Volume Model misses by 78.30 vehicles an hour on average (41% of the average count there, 189), against 89.37 (47%) for part 1's model and 152.85 (81%) for the historical-average baseline; 61% of its predictions are a good match (GEH under 5), against 50% and 37%.**

On the time test set (counts from 2025 onward at intersections it trained on), the same slice's error is 37.34 (28% of the average count, 135), against part 1's 42.44 (31%) and the baseline's 73.88 (55%). The model improves on part 1 on every slice of both test sets. Its uncertainty band got worse: it holds 70% of location test counts and 76% of time test counts, against part 1's 75% and 81% and a target of 80% (see [the band](#the-band-got-narrower)).

Part 1's write-up, [milestone-2-volume-model.md](milestone-2-volume-model.md), explains the question, the split, the baseline and the model. This page covers what part 2a changed.

## Terms used here

- **MAE** (mean absolute error): the average size of the miss between the model's median prediction and the count, in vehicles per hour. Lower is better. Since busy movements have bigger misses, each MAE here is also given as a share of the average count on the same rows.
- **GEH < 5 share**: GEH is the traffic engineer's standard fit statistic for hourly flows, √(2(m − c)² / (m + c)) for model m and count c. It allows bigger misses on busier movements. Under 5 is the usual "good match"; the share is the fraction of rows with a good match. Higher is better.
- **Band coverage**: the model predicts three values per row, the 10th, 50th and 90th percentiles (q10, q50, q90). The band is q10 to q90. If it's right, 80% of counts fall inside it. Coverage is the share that actually do.
- **Headline slice**: rows at signalized intersections in weekday peak hours (an hour starting 07:00 to 09:00 or 16:00 to 18:00), the hours and places milestone 3 simulates (D6 on #13).
- **Validation set, test sets and Confirmation Set**: every choice is made on the validation set. The two test sets (never-seen intersections and later counts) were scored once, by the final runs below. The Confirmation Set is 10% of the training intersections held out of every fit, for one check of the chosen features (see [GLOSSARY.md](../../GLOSSARY.md)).

## What part 2a added

Part 2a built seven **feature groups**, each a set of new columns from one idea (spec #25):

| Group | Columns | Issue |
|---|---|---|
| 1 lanes | lanes per approach, through and turn lanes, effective lanes after rush-hour parking rules | #31 |
| 2 turn restrictions | whether a movement was banned in that hour, from dated OpenStreetMap relations | #30 |
| 3 one-way streets | whether the approach and the exit are one-way | #29 |
| 4 turn graph | how far the road a movement turns onto carries on, and per-movement betweenness by distance and travel time | #32 |
| 5 growth factor | area traffic trends and a growth-adjusted previous count | #33 |
| 6 access and spacing | distance to the nearest expressway ramp and to the next signal | #34 |
| 7 calendar | holidays and school days | #35 |

[milestone-2-feature-selection.md](milestone-2-feature-selection.md) has every run. In short:

- **The keep rule** was fixed by Henry before the results (#36 comments, 2026-12-09). A group is kept if, added alone to the base, it lowers validation MAE by at least 1.0 vehicle an hour without making never-seen intersections more than 0.5 worse; or if removing it from the all-groups model raises validation MAE by at least 0.6, the run-to-run noise seen across four reseeded runs (Henry, 2026-12-09).
- **Kept: lanes, one-way streets, turn graph, and access and spacing** (groups 1, 3, 4, 6). The turn graph is by far the strongest: alone it lowers validation MAE by 7.64 (from 55.59 to 47.95, 14%), and it is the only group whose removal costs more than the noise (+2.54). Lanes (−1.98), one-ways (−3.69) and access and spacing (−1.88) pass the single-group rule only.
- **Not kept: turn restrictions, growth factor and calendar.** Each changed validation MAE by under 0.2 on its own. Removing the growth factor from the all-groups model improved it by 0.63.
- **Henry kept all four (2026-12-12)**, as the rule selected, though the turn graph alone scored about the same as the kept set (47.95 against 47.70). Narrowing the set after seeing the results would have been a validation choice the Confirmation Set hadn't checked.
- **Confirmed.** On the Confirmation Set, which no choice had touched, the kept set lowered MAE from 68.11 to 63.46, a gain of 4.65 vehicles an hour (7% of the base's error), and the GEH < 5 share rose from 58% to 63%. Spec #25's test asked for at least half the validation gain of 7.88, so 3.94. It passed, keeping 59% of the gain.

Two settings Henry changed for #36 also apply to the final run: early stopping waits 500 rounds without improvement before stopping (2026-12-09; part 1 waited 100), and never stops before round 2,000 (2026-12-11). A round adds one decision tree.

## Stopping rule and square-root target (#39)

After the keep decision, Henry added a small tuning step on validation only (2026-12-12). Details are under "Stopping rule and square-root target" in [milestone-2-feature-selection.md](milestone-2-feature-selection.md#stopping-rule-and-square-root-target-39).

- **Stopping rule:** a round counts as a new best only if it lowers validation MAE by more than 0.05 vehicles an hour, with the round cap raised from 8,000 to 30,000 as a safety net. The kept set then stopped by itself at round 7,366 with the same error as at the 8,000 cap (47.78 against 47.70, within noise), so more rounds don't help it.
- **Square-root target:** the model learns the square root of each count and its predictions are squared back. A miss in square roots is about half the GEH, so this trains on something close to GEH while each prediction stays a true median. Henry's rule, fixed before the run: adopt it if the validation GEH < 5 share rises by at least 0.005 and MAE rises by less than 0.6. The share rose by 0.021 (from 73.2% to 75.3%) and MAE fell by 0.13, to 47.64 (33% of validation's average count of 144). Adopted; this is the final config.
- **A wider settings search** (tree size, leaf size, bagging and so on) was moved to an Optuna search before part 2b's final run, once part 2b's features are chosen, because the best settings depend on the features (Henry, 2026-12-12). Optuna is a new dependency, so it needs a Proposed ADR first.

## Leak audit

A feature leaks if it carries information the model couldn't have when predicting, such as a count from after the row's date. [`scripts/leak_audit.py`](../../python/scripts/leak_audit.py) was extended in #37 to every feature of the final config and run on the real examples at 01:09 on 2026-12-13, before the final run (commit 8b1718e, 02:48 that day). Its output is saved as `data/leak_audit_37.log`. **All checks pass.**

| Check | What it tests | Result |
|---|---|---|
| (g) every feature audited | each of the 36 features is named against a check or a documented reason; the audit fails if a feature has neither | 36 of 36 |
| (a) point in time | same-street neighbour, previous count, area trends, turn restrictions, the turn graph and the next signal's activation all come from a date before the row's, and none lacks a source date | 0 rows fail |
| (b) held-out intersections | no neighbour or trend from a location test, validation or Confirmation Set intersection (in the refit, from a location test or Confirmation Set intersection), and no previous count at a location test intersection | 0 rows fail |
| (c) history blanking, selection | location test rows with history at prediction time | 0 of 290,988 |
| | validation-intersection rows with history at prediction time | 0 of 219,888 |
| (c) history blanking, refit | location test rows with history at prediction time | 0 of 290,988 |
| (d) one-ways before a layout change | today's one-way value on a row counted before a recorded layout change | 0 rows |
| (e) lanes before a layout change | today's lane values on such a row | 0 rows |
| (f) network before a layout change | today's Centreline network features on such a row | 0 rows |

Checks (d), (e) and (f) can't fail on this data: `traffic-sim examples` already drops every row counted before its intersection's current layout (85,476 rows), so no row is left for them to catch. They are there for a future examples build that keeps such rows.

As in part 1, two kinds of history are kept on purpose because they rehearse the time test: validation's 2024 rows at training intersections (143,040 of 165,108 have history) and time test rows (115,248 of 129,192, including all 9,912 at validation intersections). The history mask, which blanks history at a seeded 25% of training intersections so the model also learns the never-counted case, blanked 307,308 of 1,532,172 rows in selection and 393,972 of 1,907,256 in the refit. Of the 2,689,512 examples, 1,680,366 have a same-street neighbour (part 1's examples: 1,722,513; part 2a's can't take a neighbour from a Confirmation Set intersection) and 1,761,240 a previous count, as in part 1.

## Final results

The final run trained three quantile models on the 36 features, each with early stopping on validation, then refit each on training and validation together for its best round count and scored the test sets once. Best rounds: 1,306 for q10, 3,258 for q50 and 610 for q90. Training took 7,808 seconds (2 hours 10 minutes). The baseline (the median of matching past counts, part 1's historical-average baseline) was retrained on the same examples.

The test sets are the same rows as part 1's (290,988 location test and 129,192 time test rows, with identical counts), so the part 1 columns compare directly. Each MAE is followed by its share of the slice's average count.

**Location test** (intersections never seen in training):

| Slice | n | Average count | MAE, baseline | MAE, part 1 | MAE, part 2a | GEH < 5, baseline | GEH < 5, part 1 | GEH < 5, part 2a |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| All | 290,988 | 132.0 | 108.60 (82%) | 61.00 (46%) | 52.62 (40%) | 46% | 60% | 70% |
| Headline (signalized, peak) | 78,156 | 189.1 | 152.85 (81%) | 89.37 (47%) | 78.30 (41%) | 37% | 50% | 61% |
| Peak | 116,712 | 152.4 | 128.04 (84%) | 71.75 (47%) | 62.03 (41%) | 43% | 57% | 67% |
| Off-peak | 174,276 | 118.3 | 95.57 (81%) | 53.80 (45%) | 46.32 (39%) | 48% | 62% | 72% |
| Arterial | 248,136 | 150.4 | 123.03 (82%) | 68.07 (45%) | 59.08 (39%) | 42% | 58% | 67% |
| Collector | 22,872 | 35.8 | 34.12 (95%) | 27.16 (76%) | 21.03 (59%) | 61% | 72% | 81% |
| Local | 19,980 | 12.8 | 14.53 (113%) | 11.94 (93%) | 8.63 (67%) | 80% | 81% | 90% |

**Time test** (counts from 2025 onward at intersections seen in training; years since the intersection's previous count, any count):

| Slice | n | Average count | MAE, baseline | MAE, part 1 | MAE, part 2a | GEH < 5, baseline | GEH < 5, part 1 | GEH < 5, part 2a |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| All | 129,192 | 101.2 | 62.03 (61%) | 32.10 (32%) | 28.11 (28%) | 66% | 81% | 86% |
| Headline (signalized, peak) | 28,008 | 134.8 | 73.88 (55%) | 42.44 (31%) | 37.34 (28%) | 63% | 77% | 82% |
| Peak | 48,456 | 107.9 | 66.24 (61%) | 36.65 (34%) | 31.76 (29%) | 65% | 78% | 84% |
| Off-peak | 80,736 | 97.1 | 59.50 (61%) | 29.37 (30%) | 25.92 (27%) | 66% | 83% | 87% |
| Arterial | 105,840 | 118.4 | 71.66 (61%) | 35.82 (30%) | 31.55 (27%) | 63% | 81% | 85% |
| Collector | 9,744 | 34.7 | 24.94 (72%) | 19.94 (58%) | 16.55 (48%) | 72% | 80% | 86% |
| Local | 13,608 | 14.8 | 13.68 (92%) | 11.87 (80%) | 9.63 (65%) | 81% | 84% | 89% |
| 0 to 3 years since last count | 65,352 | 111.3 | 57.17 (51%) | 27.01 (24%) | 25.50 (23%) | 68% | 87% | 89% |
| 3 to 6 years | 26,040 | 113.1 | 76.80 (68%) | 44.03 (39%) | 36.74 (33%) | 60% | 73% | 81% |
| 6 to 11 years | 13,776 | 94.0 | 68.16 (72%) | 35.72 (38%) | 29.84 (32%) | 66% | 78% | 85% |
| 11 years or more | 10,080 | 94.0 | 67.04 (71%) | 39.69 (42%) | 32.08 (34%) | 65% | 76% | 82% |
| No earlier count | 13,944 | 44.0 | 47.52 (108%) | 24.63 (56%) | 19.60 (44%) | 65% | 76% | 86% |

Against part 1, the median error falls by 12% to 14% on every slice at peak, off-peak and on arterials, on both test sets, and by 17% to 28% on collectors and local streets. The GEH < 5 share rises by 9 to 10 points on the location test and by 2 to 10 on the time test. The smallest gain is on the time test within 3 years of the previous count (27.01 to 25.50, 6%), where the previous count already says most of what there is to know. Against the baseline, the model roughly halves the error on both test sets (52.62 against 108.60 at never-seen intersections, 28.11 against 62.03 on later counts).

**Validation**, for reference: MAE 47.59 (33% of the average count of 144), 57.22 at never-seen intersections and 35.35 on 2024 rows, against part 1's 55.45, 64.33 and 45.17. The two validation sets differ: part 2a's has 375,084 rows against part 1's 391,320, because the Confirmation Set was carved out of training before part 2a, taking 16,236 of validation's 2024 rows (at 78 intersections) with it. Validation also chose every setting, so its numbers are optimistic; the test sets are the honest comparison.

### The baseline moved on the time test

The retrained baseline scores 108.60 on the location test, as in part 1 (108.65), but 62.03 on the time test against part 1's 60.20. The whole change is at 32 time test intersections (7,728 rows) that are in the Confirmation Set. Their counts before 2025 now reach no fit, so the baseline has no history of its own there and falls back to similar intersections: its error on those rows rose from 67.82 to 96.70. On the other 121,464 time test rows the two baselines agree (59.72 and 59.82). LightGBM still reads those intersections' previous count as a feature (it predates the row, so it's allowed), and its error there barely changed (38.74 for part 1, 38.07 for part 2a). This page compares against the retrained baseline. Against part 1's (60.20), part 2a's time test error would be 53% below the baseline's rather than 55%.

### What the model relies on

Permutation importance shuffles one feature at a time in the validation set and measures how much the q50 model's MAE rises (the mean of 5 shuffles of 100,000 validation rows). The top 8 of 36:

| Feature | Group | MAE increase |
|---|---|---:|
| `movement` | part 1 | 46.43 |
| `last_volume` (previous count) | part 1 | 32.06 |
| `movement_betweenness_time` | 4 turn graph | 20.39 |
| `street_neighbour_volume` | part 1 | 15.40 |
| `onward_route_km` | 4 turn graph | 8.66 |
| `movement_betweenness` | 4 turn graph | 5.07 |
| `hour` | part 1 | 4.45 |
| `is_peak` | part 1 | 3.58 |

The turn graph's three columns rank third, fifth and sixth: travel-time betweenness per movement now matters more than the same-street neighbour, which ranked second in part 1. The other kept groups matter much less: `next_signal_km` 2.64, `expressway_ramp_km` 0.81, `effective_lanes` 0.80, `approach_lanes` 0.52, the one-way flags 0.36 and 0.23, and the through and turn lane counts under 0.02, which is about nothing.

## The band got narrower

Band coverage, the share of counts inside the q10 to q90 band (target 80%):

| Set | Baseline | Part 1 | Part 2a |
|---|---:|---:|---:|
| Location test | 86.7% | 75.3% | 69.6% |
| Headline slice, location test | 87.2% | 72.9% | 68.9% |
| Time test | 65.4% | 80.9% | 75.8% |
| Headline slice, time test | 63.6% | 80.2% | 78.4% |
| Validation | 77.0% | 78.8% | 72.9% |

Part 1's validation figure is on its own, larger validation set (above).

Part 2a's band misses on both sides in roughly equal shares, so it is too narrow, not shifted. At the location test, 16.1% of counts fall below q10 and 14.3% above q90 (each should be 10%); on validation, 14.4% and 12.7%; on the time test, 12.9% and 11.3%. The band is also visibly narrower: its median width at the location test is 69 vehicles an hour against part 1's 97. Of the 16.1% below q10 at the location test, 9.3 points are counts of zero (part 1: 8.2 of 11.0). Validation shows the same shortfall, so it isn't a quirk of the test sets.

The cause isn't pinned down. The q10 and q90 models stopped early: best rounds 1,306 and 610, and both trained only to the 2,000-round minimum. Part 1's also stopped early (104 and 935) with a better band, and part 1's q10 diagnosis showed more rounds can make a band worse, not better (see "The q10 early stop" in the [part 1 write-up](milestone-2-volume-model.md#the-q10-early-stop-diagnosed-2026-12-09-28)). Candidates include the square-root target, the stopping rule and the new features; none was tested on its own.

**The fix is planned for part 2b, on validation** (Henry, [#25 comment of 2026-12-13](https://github.com/henryw-ithers/traffic-simulator/issues/25)): calibrate the band on validation (conformal calibration: widen q10 and q90 until 80% of validation counts fall inside, with separate adjustments for never-counted intersections and next-year rows, in square-root units), and tune q10 and q90 separately, on their own pinball loss, in the Optuna search. The test sets are spent, so part 2a's band stands as it is.

## OpenStreetMap coverage and sources

The lane, one-way and restriction features lean on OpenStreetMap, whose tags are uneven. [milestone-2-osm-coverage.md](milestone-2-osm-coverage.md) has the full tables; in short:

- **`lanes`** is tagged on 87.3% of signalized Study Area approaches and about 90% of arterial ones. **`turn:lanes`** is tagged on only 15.3% of signalized approaches, and **`parking:*`** on 8.8%, so turn-lane counts are mostly unknown and effective lanes mostly come from defaults.
- **Source shares in the final examples** (one row per counted hourly movement; checked on the examples the final run used). In the Study Area, lane counts come from OpenStreetMap for 78.9% of rows and from road-class defaults for the rest. Parking, which sets effective lanes, comes from OpenStreetMap tags for 5.2%, from the researched rush-hour by-law rules for 11.2% and from defaults for 83.5%. Turn-lane counts are present for 10.3% of Study Area rows. Citywide, 50.2% of rows have lanes from OpenStreetMap.
- **Matching:** 11.9% of signalized approaches have no matched OpenStreetMap road (3.6% of all approaches), mostly big junctions mapped as separate carriageways.
- **One-ways** come from the Centreline's one-way code, not OpenStreetMap.

This may be why the lane columns add little: the single-group gain of lanes (−1.98) is real, but `through_lanes`, `left_turn_lanes` and `right_turn_lanes` barely register in importance, and they're mostly defaults or unknown.

## Restriction diagnostic

[milestone-2-turn-restrictions.md](milestone-2-turn-restrictions.md) tests whether today's map describes past counts: a movement banned by today's OpenStreetMap restrictions, or a wrong-way movement on today's one-way streets, should count about zero. Rerun for this page on the final examples (`scripts/restriction_diagnostic.py`, same numbers as that page):

- **One-ways hold up.** Since 2015, 82% to 91% of wrong-way rows count 5 or fewer vehicles an hour in every year.
- **Restrictions hold up only about half the time.** Since 2014, 48% to 63% of banned rows count 5 or fewer, with no rise towards today. Most of the gap is restrictions that don't mean what the count's movement means: bans between two carriageways of a divided road, and bans at the main node where a slip lane or ramp still carries the turn.

That's consistent with the turn restriction group not being kept (−0.01 alone). The turn graph still leaves out turns banned all day, so restriction errors reach the kept model through it.

## The saved model and `traffic-sim predict`

A full `train` run now saves its three refit models, the ones that scored the test sets. They are in `data/models/part2a_final/model/` and logged to MLflow with the run:

- `q10.txt`, `q50.txt`, `q90.txt`: LightGBM model files;
- `config.yaml` and `split.yaml`: the Model Config and the split they were trained with.

`traffic-sim predict MODEL_DIR --examples ROWS.parquet --out OUT.parquet` predicts any table with the examples' columns the way the refit read the test sets: same-street neighbours from the refit columns, history blanked at location test intersections, predictions squared back from square roots and sorted so q10 ≤ q50 ≤ q90. A fixture test checks that it reproduces a run's test predictions, with and without the square-root target. For this page it was also run on the real saved model for 15,723 sampled test rows (written outside `data/`): every q10, q50 and q90 matched the run's predictions exactly.

**Deferred: predicting where there's no count row.** `predict` needs rows shaped like the examples, and `examples` builds features only from counts. Predicting any intersection, approach, movement, date and hour (a query mode) was moved out of #37 by Henry on 2026-12-13. It comes after part 2b's features and before milestone 3's demand build, which will call it; its design (which date, approaches from Centreline legs, how history is used) depends on how the demand build calls it.

## Known limits

- **The band is too narrow** (above): 70% of location test counts and 76% of time test counts against the 80% target, worse than part 1. Not fixed in part 2a; calibration on validation is planned for part 2b.
- **The baseline comparison on the time test** depends on which baseline: the retrained one has no history at 32 Confirmation Set intersections (above).
- **Features were selected before the target changed.** The groups were chosen with the plain target and the square-root target was adopted afterwards; they weren't re-selected under it.
- **LightGBM settings aren't tuned.** Learning rate 0.1, 63 leaves and the rest are part 1's. The Optuna search comes before part 2b's final run.
- **One seed per comparison.** Selection differences under about 0.6 vehicles an hour can't be told apart from chance ([feature selection, known limits](milestone-2-feature-selection.md#known-limits)).
- **Today's map describes old counts.** Lanes, one-ways, speeds and the network come from today's OpenStreetMap and Centreline. Rows counted before a recorded layout change are dropped, but layout history covers only a few corridors, so elsewhere an old count is assumed to describe today's road. Restrictions are dated only to the year, and restrictions removed before today aren't known.
- **OpenStreetMap tags are thin where it matters for lanes.** Turn lanes and parking are mostly unknown or defaults (above).
- **Validation was reused** for selection, tuning and early stopping, so validation numbers are optimistic. The Confirmation Set was scored once, and the test sets once.
- **Part 1's limits still apply**: counts measure throughput, not demand, at saturated intersections; uncounted hours aren't filled; results are hourly.

## Henry's decisions in part 2a

| Date | Decision |
|---|---|
| 2026-12-09 | Keep rule (single-group or drop-one), noise width 0.6, early-stopping patience 500 (#36) |
| 2026-12-09 | Turn restrictions: right-on-red, slip-lane and divided-road columns; the divided-road test (#30) |
| 2026-12-10 | Default speeds by road class for travel-time betweenness (#32) |
| 2026-12-11 | No early stop before round 2,000 (#36) |
| 2026-12-12 | Keep all four selected groups (#36) |
| 2026-12-12 | Add a small tuning step before #37: minimum-improvement stopping (0.05, cap 30,000) and the square-root target, with its adoption rule; settings search moved to Optuna before part 2b (#25, #39) |
| 2026-12-13 | Query-mode prediction moved out of #37, after part 2b (#37) |
| 2026-12-13 | Part 2b: band calibration on validation and separate q10 and q90 tuning, after this run's band result (#25) |

## Reproducing

From `python/`, with the examples built from commit 9509324 (the configs pin their provenance, and `train` refuses other examples):

```bash
uv run python scripts/leak_audit.py ../data/marts/examples.parquet configs/ablation/lightgbm_part2a_kept_sqrt.yaml > ../data/leak_audit_37.log
uv run traffic-sim train configs/ablation/lightgbm_part2a_kept_sqrt.yaml --out-dir ../data/models/part2a_final
uv run traffic-sim train configs/baseline_part2a.yaml
uv run traffic-sim predict ../data/models/part2a_final/model --examples ROWS.parquet --out OUT.parquet
uv run python scripts/restriction_diagnostic.py ../data ../data/marts/examples.parquet OUT.csv
```

`data/` is gitignored, so the predictions, metrics, saved model and leak audit log live only in the local store and in MLflow. The baseline-on-Confirmation-Set comparison above is a join of both baselines' `predictions.parquet` on the Confirmation Set's intersection ids in `reference/split.yaml`.

Contains information licensed under the Open Government Licence - Toronto.
