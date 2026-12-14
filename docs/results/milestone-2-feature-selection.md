# Part 2a feature selection: single groups, bundles, drop-one and confirmation

**Dates:** runs 2026-12-10 to 2026-12-12
**Issues:** [#36](https://github.com/henryw-ithers/traffic-simulator/issues/36) and the tuning step [#39](https://github.com/henryw-ithers/traffic-simulator/issues/39) (milestone 2 part 2a, spec [#25](https://github.com/henryw-ithers/traffic-simulator/issues/25))
**Examples:** the leak-audited examples built from commit 9509324 (sources: Toronto Centreline, intersection file, signals and TMCs downloaded 2026-12-04; TTC GTFS 2026-12-08; Geofabrik Ontario extract 2026-12-08 and its yearly snapshots 2026-12-09). Every config pins this provenance, and `train` refuses any other examples. OpenStreetMap data © OpenStreetMap contributors, ODbL 1.0.

## What this is

Part 2a built seven **feature groups**. A feature group is a set of new columns the Volume Model can learn from, built from one idea:

| Group | Columns |
|---|---|
| 1 lanes | `approach_lanes`, `through_lanes`, `left_turn_lanes`, `right_turn_lanes`, `effective_lanes` |
| 2 turn restrictions | `turn_banned`, `right_on_red_banned`, `turn_banned_via_slip_lane`, `turn_banned_at_divided_road` |
| 3 one-way streets | `approach_one_way`, `exit_one_way` |
| 4 turn graph | `onward_route_km`, `movement_betweenness`, `movement_betweenness_time` |
| 5 growth factor | `area_trend`, `recent_area_trend`, `growth_adjusted_last_volume` |
| 6 access and spacing | `expressway_ramp_km`, `next_signal_km` |
| 7 calendar | `is_holiday`, `is_school_day` |

Adding a group can help, do nothing, or hurt (more columns give the model more chances to fit noise). This ticket decides which groups to keep, using rules Henry fixed before seeing these results (spec #25, changed in the #36 comments on 2026-12-09).

### How each run is measured

Every run trains only the median model (`--q50-only`: the model that predicts the middle of the likely range). It learns on the training rows and is scored on the **validation set**, rows it never trained on. The test sets are not opened.

- **MAE** (mean absolute error): the average size of the miss, in vehicles per hour. Lower is better. A gain of 1.0 means the predictions are off by one vehicle an hour less, on average.
- **GEH < 5 share**: the share of rows whose GEH statistic is under 5. GEH is the traffic-engineering measure of how far a modelled flow is from a count; it allows bigger misses on busier movements. Under 5 is the usual "good match". Higher is better.
- Validation has two halves, and MAE is given for each:
  - **unseen intersections** (209,976 rows): intersections the model never saw a count at. This rehearses predicting a never-counted intersection.
  - **2024 rows, other intersections** (165,108 rows): the last year before the cut-off at intersections it did see. This rehearses predicting next year.
  - **overall** is all 375,084 rows.

### Settings shared by every run

Learning rate 0.1, at most 8,000 rounds (a "round" adds one small decision tree), seed 20261204, the frozen split with the Confirmation Set held out.

**Early stopping** stops training once validation MAE hasn't improved for a set number of rounds (the "patience"), and keeps the model from its best round. Henry set two things for #36:

- **Patience 500 rounds** (2026-12-09; part 1 used 100). A reseeded base showed that patience 100 sometimes stopped at a temporary low point (one run at 265 rounds).
- **No stop before round 2,000** (2026-12-11, the new `early_stopping_min_rounds` config field). The first all-groups run stopped at its best round 367 with MAE 52.34, while its own subset, the network rules bundle, scored 47.75. The drop-lanes run stopped the same way (best round 395). A model that stops that early hasn't learned the data. Training never stops before round 2,000 now, but the best round is still picked from round 1 on.

The minimum doesn't change the 13 runs made before it existed: their earliest stop was at round 5,437 (the base: best round 4,937 plus 500 rounds of patience). A stop after round 2,000 is unaffected by the minimum (a test checks that such a run gives the same best round and the same predictions). Their MLflow runs are kept. Their configs now say `early_stopping_min_rounds: 2000` so the record matches the rule; the runs' logged `config_sha256` is from before that line was added. The all-groups and drop-lanes runs were rerun with the minimum. Drop-growth, drop-access-spacing and drop-calendar were first run with it (the drop-growth run in progress was killed by a reboot on 2026-12-11).

**Noise.** Four runs of the old base that differ only in their seed scored 56.80, 56.68, 57.31 and 59.18, so normal runs differ by about 0.6 (Henry, 2026-12-09). A difference under about 0.6 can be chance.

## The keep rule

Henry's rule (#36 comments, 2026-12-09). A group is **kept** if either:

1. **Single-group rule:** added alone to the base, it lowers validation MAE by **at least 1.0**, and doesn't make unseen intersections **more than 0.5 worse**; or
2. **Drop-one rule:** removing it from the all-groups model raises validation MAE by **at least 0.6** (one noise width).

The two bundles (declared in spec #25 before any result) are reported, but the rule doesn't use them. The Confirmation Set check is the backstop.

## Results

Every config is in [`python/configs/ablation/`](../../python/configs/ablation/) as `lightgbm_part2a_<run>.yaml`, with its result in its header comment. MLflow run ids are the first 8 characters; the store is `data/mlflow/mlflow.db`.

### Base

| Run | MLflow | Best round | Overall MAE | Unseen MAE | 2024 MAE | GEH < 5 |
|---|---|---:|---:|---:|---:|---:|
| base | 3b2f17bf | 4,937 | 55.59 | 64.90 | 43.75 | 0.666 |

At patience 100 the same config scored 56.80 (best round 1,552). The longer patience alone gains 1.2.

### Single groups (base plus one group)

"Change" is the run minus the base: negative is better.

| Group | MLflow | Best round | Overall MAE | Change | Unseen MAE | Unseen change | 2024 change | GEH < 5 | Single-group rule |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| 1 lanes | 5687373c | 7,938 | 53.61 | −1.98 | 62.47 | −2.42 | −1.41 | 0.675 | **pass** |
| 2 turn restrictions | 5c6747ce | 7,988 | 55.58 | −0.01 | 64.30 | −0.60 | +0.74 | 0.665 | fail (under 1.0) |
| 3 one-way streets | ba17c082 | 8,000 | 51.89 | −3.69 | 60.54 | −4.35 | −2.85 | 0.704 | **pass** |
| 4 turn graph | 51b4c21c | 7,772 | 47.95 | −7.64 | 57.16 | −7.74 | −7.51 | 0.725 | **pass** |
| 5 growth factor | aa91dcdb | 7,920 | 55.45 | −0.13 | 64.35 | −0.55 | +0.39 | 0.661 | fail (under 1.0) |
| 6 access and spacing | 45fcf1e2 | 7,890 | 53.71 | −1.88 | 63.93 | −0.96 | −3.04 | 0.671 | **pass** |
| 7 calendar | 747f1c60 | 7,839 | 55.55 | −0.03 | 64.46 | −0.44 | +0.48 | 0.658 | fail (under 1.0) |

At patience 100, groups 2 and 7 passed the old 0.5 rule (gains 1.09 and 0.99 against a base of 56.80). Against a base trained as long as they were, they gain almost nothing. The calendar config's #35 comment already suspected that its gain came from training longer, not from the features.

### Bundles (base plus the bundle's groups)

| Bundle | Groups | MLflow | Best round | Overall MAE | Change | Unseen change | GEH < 5 | Compared with its best group alone |
|---|---|---|---:|---:|---:|---:|---:|---|
| network rules | 2, 3, 4 | 89c535ae | 7,973 | 47.75 | −7.84 | −8.05 | 0.730 | 0.20 better than turn graph alone: within noise |
| capacity | 1, 2 | 13195f85 | 6,749 | 53.81 | −1.78 | −1.90 | 0.679 | 0.20 worse than lanes alone: within noise |

Neither bundle shows groups that help only together. Turn restrictions add nothing beside lanes, and one-ways and restrictions add almost nothing beside the turn graph (it already knows which turns exist: a turn the wrong way along a one-way or an all-day banned turn isn't in the graph).

### All groups and drop-one

| Run | MLflow | Best round | Overall MAE | Cost of removing the group | Unseen change | 2024 change | GEH < 5 | Drop-one rule |
|---|---|---:|---:|---:|---:|---:|---:|---|
| all groups | 6c578c41 | 7,962 | 47.91 | | | | 0.728 | |
| drop 1 lanes | cb3eb0ba | 7,960 | 48.09 | +0.18 | +0.06 | +0.33 | 0.731 | fail (under 0.6) |
| drop 2 turn restrictions | 4ab49912 | 7,457 | 47.93 | +0.02 | −0.04 | +0.10 | 0.727 | fail |
| drop 3 one-way streets | 611ae341 | 5,172 | 47.82 | −0.09 | −0.33 | +0.23 | 0.733 | fail |
| drop 4 turn graph | 874fc37b | 5,887 | 50.45 | +2.54 | +2.36 | +2.78 | 0.715 | **pass** |
| drop 5 growth factor | e716efb4 | 7,795 | 47.27 | −0.63 | −0.94 | −0.25 | 0.734 | fail |
| drop 6 access and spacing | f2ecde21 | 8,000 | 47.53 | −0.38 | −0.87 | +0.24 | 0.730 | fail |
| drop 7 calendar | a62a9cd3 | 8,000 | 47.61 | −0.30 | −0.77 | +0.29 | 0.730 | fail |

"Cost" is the drop-one run minus all groups: positive means the group was helping. A negative cost means the model did better without it.

All groups (47.91) is no better than the turn graph alone (47.95). Only the turn graph is clearly needed once everything else is present. Removing the growth factor improves the model by 0.63, just over one noise width, and removing access and spacing or calendar by about 0.3 to 0.4, mostly at unseen intersections.

Superseded runs, kept in MLflow for the record: all groups d59aa57a (best round 367, MAE 52.34) and drop lanes f94720af (best round 395, MAE 52.29), both from before the 2,000-round minimum.

## Decision under the rule

| Group | Single-group rule | Drop-one rule | Kept? |
|---|---|---|---|
| 1 lanes | pass (−1.98, unseen −2.42) | fail (+0.18) | **kept** |
| 2 turn restrictions | fail (−0.01) | fail (+0.02) | not kept |
| 3 one-way streets | pass (−3.69, unseen −4.35) | fail (−0.09) | **kept** |
| 4 turn graph | pass (−7.64, unseen −7.74) | pass (+2.54) | **kept** |
| 5 growth factor | fail (−0.13) | fail (−0.63) | not kept |
| 6 access and spacing | pass (−1.88, unseen −0.96) | fail (−0.38) | **kept** |
| 7 calendar | fail (−0.03) | fail (−0.30) | not kept |

**Kept set: groups 1 (lanes), 3 (one-way streets), 4 (turn graph) and 6 (access and spacing).** Config: [`lightgbm_part2a_kept.yaml`](../../python/configs/ablation/lightgbm_part2a_kept.yaml).

Three of the kept groups (lanes, one-ways, access and spacing) pass only the single-group rule. Next to the other groups, removing them costs under 0.6, or nothing. The rule is "either", so they are kept, and the Confirmation Set check tests the set as a whole.

**Henry's decision (2026-12-12): keep all four, as the rule selected.** The turn graph alone (47.95) does about as well as the kept set (47.70), so keeping only the turn graph was considered. It was declined: the rule was fixed before the results, and narrowing the set after seeing them would be a choice made on validation that the Confirmation Set hadn't checked.

## Confirmation

The **Confirmation Set** is 10% of the training intersections, drawn with its own seed before part 2 (#27). None of its counts (177,276 rows before the test cut-off) has reached a fit, early stopping or any comparison above. It checks that the kept set's gain isn't an artefact of choosing on validation: if the gain came from validation's quirks, it would shrink on intersections no decision has touched. Spec #25's test: the kept set must keep **at least half of its validation gain** there. A shortfall goes to Henry, not adjusted.

How it was scored (`train --q50-only --confirm`, new in #36): the same median model each run selects on validation (trained on training rows, early stopping on validation) also predicts the Confirmation Set's rows. Its intersections were never in training, so their history columns (last count, years since it) are blanked, as at validation's unseen intersections. The set was scored twice, once with the kept set and once with the base, since the gain is the difference between the two. Both runs were made after the keep decision above, and nothing was changed after them.

| Run | MLflow | Best round | Validation MAE | Unseen MAE | Confirmation MAE | Confirmation GEH < 5 |
|---|---|---:|---:|---:|---:|---:|
| base | 26fe2355 | 4,937 | 55.59 | 64.90 | 68.11 | 0.578 |
| kept set (groups 1, 3, 4, 6) | 86c5d70a | 7,971 | 47.70 | 57.02 | 63.46 | 0.626 |
| gain (base minus kept) | | | 7.88 | 7.87 | **4.65** | +0.047 |

The base's confirmation run reproduced its selection run exactly (validation MAE 55.5874, best round 4,937), as deterministic training should.

**Result: confirmed.** The kept set lowers Confirmation Set MAE by 4.65 vehicles an hour. Half its validation gain is 3.94, so it keeps 59% of the gain and passes. The test passes against the unseen-intersection gain too (half of 7.87 is 3.94): the Confirmation Set's rows all look never counted, so that is the closer comparison.

The gain is smaller there than on validation (4.65 against 7.88), and both models miss by more on the Confirmation Set (68.1 and 63.5) than at validation's unseen intersections (64.9 and 57.0). Some shrinkage is expected when the choice was made on validation. Why both models find the Confirmation Set harder wasn't investigated: that would mean studying its rows, which its single use rules out.

The kept set also scores 0.20 better on validation than all seven groups (47.70 against 47.91), within noise: leaving out groups 2, 5 and 7 costs nothing.

## Stopping rule and square-root target (#39)

After the keep decision, Henry added a small tuning step before #37 (2026-12-12, [#39](https://github.com/henryw-ithers/traffic-simulator/issues/39)). It answers two questions about the kept set, on validation only; the Confirmation Set isn't scored again. A wider search of LightGBM settings, with Optuna, waits until part 2b's features are chosen, because the best settings depend on the feature set.

**The new stopping rule.** Patience 500 and the 2,000-round minimum stay. Two things are added:

- **Minimum improvement 0.05:** a round only counts as a new best if it lowers validation MAE by more than 0.05 vehicles. So a run stops once 500 rounds bring less than 0.05 between them, about a twelfth of the 0.6 noise width.
- **Cap raised to 30,000 rounds,** a safety net.

Every run now saves its validation error at every round (`validation_curve.parquet`).

**The square-root target.** The model learns the square root of each count, and its predictions are squared back. A miss in square roots is about half the GEH, so this trains on something close to GEH while keeping the median's meaning. Henry's rule, fixed before the run: adopt it if the validation GEH < 5 share rises by at least 0.005 (the share's noise width) and validation MAE rises by less than 0.6.

Both runs are `--q50-only`, validation only. Validation's average count is 144 vehicles an hour, so an MAE of 47.7 is a miss of about 33% of the average count.

| Run | MLflow | Stopped / best round | Validation MAE | GEH < 5 | Unseen MAE | Unseen GEH < 5 | 2024 MAE | 2024 GEH < 5 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| kept set, 8,000 cap (#36) | 86c5d70a | 8,000 / 7,971 | 47.70 | 0.731 | 57.02 | 0.671 | 35.85 | 0.807 |
| reference: new stopping rule | 0436f956 | 7,366 / 6,866 | 47.78 | 0.732 | 57.12 | 0.671 | 35.89 | 0.809 |
| square-root target | 12a4cd35 | 3,758 / 3,258 | **47.64** | **0.753** | 57.23 | **0.695** | **35.45** | **0.828** |

**More rounds don't help.** The reference run stopped by itself at round 7,366, far below the cap. Its saved curve shows the gains fading: validation error (weighted as early stopping weights it) fell by about 1.1 between rounds 1,000 and 2,000, about 0.2 between rounds 4,000 and 5,000, about 0.1 between rounds 5,000 and 6,000, and by less than 0.05 per 500 rounds after round 6,866. Its MAE (47.78) matches the 8,000-round run (47.70) within noise. The 8,000-round cap wasn't holding the kept set back, and #36's comparisons were close to convergence.

**Result: the square-root target is adopted.** The GEH < 5 share rose by 0.021 (2.1 percentage points), four times the 0.005 the rule asked for, and validation MAE fell by 0.13. The share rose in both halves of validation: by 0.023 at unseen intersections and by 0.019 on 2024 rows. MAE at unseen intersections rose by 0.11 (0.2%), well inside the noise. The run also reached its best in half the rounds and took 48 minutes against 1 hour 46. The final config for #37 is [`lightgbm_part2a_kept_sqrt.yaml`](../../python/configs/ablation/lightgbm_part2a_kept_sqrt.yaml).

Two details of the stopping rule: the 0.05 is measured on the weighted validation error early stopping uses (pandemic-period rows count half), not the unweighted MAE reported above. And with a minimum improvement, the kept round is the last one that beat the best by more than 0.05, so a model can sit up to about 0.05 above its lowest point. Both are well inside the noise.

## Known limits

- **The 8,000-round cap binds.** Most runs' best round is within 500 of 8,000 (the five runs that log their rounds trained, all groups and four drop-ones, all trained the full 8,000), so they were still improving slowly when the cap stopped them. The comparisons are at the same round budget, not at convergence. The base stopped by itself at round 5,437. A higher cap or a lower learning rate would change every number here and wasn't part of #36. #39 later measured the higher cap for the kept set: it gains nothing beyond noise (see above).
- **The noise estimate is from patience 100.** The 0.6 noise width came from four seeds at patience 100, where one run stopped early. Runs at patience 500 and with the minimum may vary less. It wasn't remeasured.
- **One seed per run.** Every comparison is a single run, so differences under about 0.6 (most drop-one costs, both bundles against their best group) can't be told apart from chance.
- **Single-group results are reruns.** The single-group numbers recorded with each group (#29 to #35) were at patience 100 on earlier example builds. The ones here replace them for selection. The base and the seven single-group configs were rerun at patience 500 because the single-group rule compares each group with the base, and those comparisons are only fair under the same settings and the same examples. The #36 plan in the issue comments didn't list these reruns.
- **How the Confirmation Set was scored wasn't fixed in advance.** The choices in "Confirmation" above were made while building `--confirm`, following the existing selection design, without Henry ruling on them first: the median model selected on validation is the one scored, history is blanked at Confirmation Set intersections, the base is scored too, and the half-gain test uses overall validation MAE. The result passes whichever validation gain the test uses (overall or unseen intersections).
- **More rounds were measured only for the kept set.** #39's reference run, with a 30,000-round cap and a saved curve, showed the kept set gains nothing beyond noise past round 8,000. The other #36 runs weren't rerun, so whether the cap held any of them back is inferred, not measured.
- **Features were chosen before the target changed.** The groups were selected with the plain target, and the square-root target was adopted afterwards. They aren't re-selected under it. The LightGBM settings themselves (tree size, leaf size, bagging and so on) aren't tuned until part 2b's Optuna search.
