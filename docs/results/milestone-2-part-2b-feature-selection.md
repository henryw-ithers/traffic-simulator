# Milestone 2 part 2b: feature selection

Issue [#52](https://github.com/henryw-ithers/traffic-simulator/issues/52), spec [#40](https://github.com/henryw-ithers/traffic-simulator/issues/40). The keep rule was written before any part 2b model was scored, and the thresholds were fixed before any feature group was trained. All of #52's runs are done, and the midblock run (#56) was added after them under the same rule.

## Result

**One group is kept: midblock counts** ([#56](https://github.com/henryw-ithers/traffic-simulator/issues/56)), added after the first ten runs and tested by the same rule. None of the first seven groups passes alone, and none of the three bundles passes. Midblock counts lower validation MAE by 1.27 and never-seen MAE by 1.28, so they pass. As the only kept group there are no drop-one runs. Part 2b's model has part 2a's 36 features plus the six midblock columns, and the settings search (#53) starts from that.

## The keep rule

Part 2a's rule, with its thresholds scaled to run-to-run noise measured again on part 2b's base model (spec #40).

**Noise width** (Henry, 2026-12-18): 1.9 times the sample standard deviation of validation MAE (mean absolute error, in vehicles an hour) over five runs of the base that differ only in their seed, with no run left out. Part 2a's noise width of 0.6 was the gap between the highest and lowest of three of its four runs, which is 1.9 times those three runs' standard deviation (0.33).

A feature group is kept if it passes either test:

| Test | Part 2a | Part 2b |
|---|---|---|
| Added alone to the base, it lowers validation MAE by at least | 1.0 | 1.67 noise widths |
| ...and raises MAE at never-seen intersections by no more than | 0.5 | 0.83 noise widths |
| Removed from the full kept set, it raises validation MAE by at least | 0.6 | 1 noise width |

The second and third columns have the same proportions: 1.0 / 0.6 = 1.67 and 0.5 / 0.6 = 0.83.

## The base and its noise

The base is part 2a's final model ([`lightgbm_part2b_base.yaml`](../../python/configs/ablation/lightgbm_part2b_base.yaml): same 36 features and settings) retrained on part 2b's examples, which have a new Confirmation Set. Four more runs change only the seed. All are median-only (`--q50-only`), trained 2026-12-18. MAE is in vehicles an hour; the average validation count is 144.3.

| Seed | MLflow run | Best round | Validation MAE | Never-seen intersections MAE | 2024 rows MAE | GEH < 5 share |
|---|---|---|---|---|---|---|
| 20261204 (base) | 9abef9b0 | 4,199 | 47.43 | 57.20 | 34.76 | 0.754 |
| 20261218 | 56c0c0d9 | 3,083 | 47.92 | 57.80 | 35.10 | 0.752 |
| 20261219 | 79e7f251 | 3,315 | 47.35 | 56.92 | 34.94 | 0.753 |
| 20261220 | ec27338a | 4,330 | 46.90 | 56.20 | 34.84 | 0.756 |
| 20261221 | 7c033bac | 4,131 | 47.12 | 56.53 | 34.93 | 0.754 |
| Mean | | | 47.34 | 56.93 | 34.92 | 0.754 |
| Standard deviation | | | 0.382 | 0.618 | 0.127 | 0.002 |

Noise width: 1.9 × 0.382 = **0.73**. The thresholds:

| Test | Noise widths | Vehicles an hour |
|---|---|---|
| Added alone, lowers validation MAE by at least | 1.67 | **1.21** |
| ...and raises MAE at never-seen intersections by no more than | 0.83 | **0.60** |
| Removed from the full kept set, raises validation MAE by at least | 1 | **0.73** |

As in part 2a, each group is compared with the base run (47.43 overall, 57.20 at never-seen intersections), not the mean.

Part 2a's final model scored 47.64 on its own validation rows (run 12a4cd35). Part 2b's validation half from 2024 has 3,204 fewer rows (the new Confirmation Set's), so the two numbers aren't on identical rows.

**How far to trust the thresholds.** Five runs give only a rough standard deviation. The never-seen score also varies more between seeds (0.62) than the overall score (0.38), so a group with no real effect there could exceed the 0.60 limit by chance about one time in four.

**The examples.** All 2,689,512 rows match part 2a's one for one, and of the base's features only `street_neighbour_volume` and `street_neighbour_km` changed. The leak audit (`scripts/leak_audit.py`) passes every check on the base's 36 features and the 13 new ones.

## Single-group runs

Each run is the base plus one group, with the base's seed and settings (`python/configs/ablation/lightgbm_part2b_<group>.yaml`, trained 2026-12-19). Changes are against the base run; negative is better. To pass, a group must lower validation MAE by at least 1.21 and raise never-seen MAE by no more than 0.60.

| Group | MLflow run | Best round | Validation MAE | Change | Never-seen change | 2024 rows change | GEH < 5 share | Passes alone |
|---|---|---|---|---|---|---|---|---|
| Population | 5b4bd356 | 3,629 | 47.29 | −0.14 | −0.13 | −0.15 | 0.755 | no |
| Bike lanes | da1f5f49 | 3,820 | 47.48 | +0.05 | +0.09 | 0.00 | 0.754 | no |
| TTC trips | e17d5484 | 3,164 | 47.54 | +0.11 | −0.11 | +0.40 | 0.754 | no |
| Businesses | 62e02abb | 3,619 | 47.60 | +0.17 | +0.19 | +0.13 | 0.755 | no |
| Trip generators | f0985ae4 | 3,167 | 47.68 | +0.25 | +0.46 | −0.02 | 0.755 | no |
| Floor space | 64aa46e0 | 3,190 | 47.80 | +0.37 | +0.58 | +0.10 | 0.752 | no |
| Weather | c3190805 | 2,390 | 48.15 | +0.72 | +0.87 | +0.54 | 0.752 | no |

**No group passes alone.** Six of the seven changes are within about half a noise width (0.73). Weather's is one whole noise width, in the wrong direction. Its run also stopped earliest (round 2,390; the base runs stopped between 3,083 and 4,330); why wasn't tested.

### Gains by filled and blank rows

A row is filled if every column of the group has a value. The last column is how much the same rows' MAE varies between the five base runs (one standard deviation), to judge each change against.

| Group | Rows | Count | Base MAE | Change | Seed standard deviation |
|---|---|---|---|---|---|
| Population | filled | 145,044 | 40.31 | −0.09 | 0.22 |
| | blank | 226,836 | 51.98 | −0.17 | 0.51 |
| Bike lanes | filled | 364,146 | 47.33 | +0.05 | 0.38 |
| | blank | 7,734 | 52.17 | +0.12 | 0.69 |
| TTC trips | filled | 223,140 | 39.99 | +0.39 | 0.21 |
| | blank | 148,740 | 58.58 | −0.32 | 0.71 |
| Businesses | filled | 242,064 | 39.61 | +0.11 | 0.28 |
| | blank | 129,816 | 62.01 | +0.28 | 0.69 |
| Trip generators | filled (all rows) | 371,880 | 47.43 | +0.25 | 0.38 |
| Floor space | filled | 228,048 | 38.48 | +0.31 | 0.27 |
| | blank | 143,832 | 61.62 | +0.48 | 0.68 |
| Weather | filled | 240,912 | 39.67 | +0.65 | 0.28 |
| | blank (nearly always rainfall, before December 2013) | 130,968 | 61.71 | +0.87 | 0.69 |

Blank rows don't hide a gain: no group clearly helps where it has data.

One further cut, chosen after seeing the results and not part of the rule: on the 37,263 rows (10%) whose approach has a bike facility, the bike lanes group lowers MAE by 1.10 (seed standard deviation 0.28), with no change in the GEH < 5 share. It was one of several cuts looked at, so it is a lead and not a finding, and it amounts to about 0.11 over all rows.

### Trip generators

The trip-generator group gives no measurable gain alone: MAE rises by 0.25 overall and by 0.46 at never-seen intersections, both within noise. On the 129,492 rows with a trip generator within 500 m, the change is +0.06.

## Bundle runs

The three bundles were declared in spec #40 before any result. Each run is the base plus all of the bundle's columns (`lightgbm_part2b_bundle_<name>.yaml`, trained 2026-12-19) and faces the same test as a single group. Changes are in validation MAE against the base run; negative is better.

| Bundle | MLflow run | Best round | Validation MAE | Change | Never-seen change | 2024 rows change | GEH < 5 share | Passes |
|---|---|---|---|---|---|---|---|---|
| Population, TTC trips | e3fd9165 | 4,580 | 47.57 | +0.14 | +0.21 | +0.06 | 0.753 | no |
| Street space (bike lanes, TTC trips) | 29271449 | 3,914 | 47.67 | +0.24 | +0.22 | +0.26 | 0.755 | no |
| Activity (population, businesses, floor space, trip generators) | 84b21aa2 | 3,609 | 47.77 | +0.34 | +0.80 | −0.24 | 0.753 | no |

Against the groups alone:

| Bundle | Change | Sum of its groups' changes | Its best single group |
|---|---|---|---|
| Population, TTC trips | +0.14 | −0.03 | −0.14 (population) |
| Street space | +0.24 | +0.16 | +0.05 (bike lanes) |
| Activity | +0.34 | +0.65 | −0.14 (population) |

All of these are within half a noise width, so they show no sign that the groups work better together.

By rows where every column of the bundle is filled, and the rest:

| Bundle | Rows | Count | Base MAE | Change | Seed standard deviation |
|---|---|---|---|---|---|
| Population, TTC trips | filled | 120,276 | 40.05 | +0.16 | 0.22 |
| | any blank | 251,604 | 50.96 | +0.13 | 0.48 |
| Street space | filled | 219,843 | 39.99 | +0.32 | 0.21 |
| | any blank | 152,037 | 58.19 | +0.13 | 0.70 |
| Activity | filled | 128,364 | 38.52 | +0.02 | 0.19 |
| | any blank | 243,516 | 52.12 | +0.52 | 0.50 |

**The bike lanes lead didn't hold up.** On approaches with a bike facility, where bike lanes alone lowered MAE by 1.10, the street space bundle, which includes the same column, lowers it by 0.20, inside the seed-to-seed variation of 0.28.

**Trip generators** don't help in the activity bundle either, so they are not kept.

## Midblock counts (#56)

Added after #52's ten runs, and judged by the same rule and thresholds, which were not changed. The group is six columns: for the street a movement enters on (approach) and the street it leaves on (exit), the hourly volume of the nearest City midblock count within 1 km along that street, its distance in km and its age in years. Only counts that ended before the turning count's date are used; the leak audit checks this.

The run is the base plus these six columns, with the base's seed and settings (`python/configs/ablation/lightgbm_part2b_midblock.yaml`, trained 2026-12-20). Its examples are the part 2b examples rebuilt with the midblock columns: every row and the base's 36 features and label are identical, and floor space (not used here) differs on 36,192 rows by under a billionth of a square metre, from summation order.

| Group | MLflow run | Best round | Validation MAE | Change | Never-seen change | 2024 rows change | GEH < 5 share | Passes alone |
|---|---|---|---|---|---|---|---|---|
| Midblock counts | 15136963 | 2,328 | 46.16 | −1.27 | −1.28 | −1.25 | 0.761 | **yes** |

**It passes, narrowly.** The gain of 1.27 is just above the 1.21 needed, and against the mean of the five base seeds rather than the base run it is 1.18, just below. The rule compares with the base run, so the group is kept. Its two volume columns are the 7th and 9th most important features by permutation.

**The gain comes from rows with both counts, and rows with neither get worse.** Changes against the base run, with the five base seeds' standard deviation on the same rows:

| Rows | Validation rows | Average count | Change | Seed sd | GEH < 5 share |
|---|---|---|---|---|---|
| Approach and exit both have a count | 139,061 | 231.3 | −4.25 | 0.34 | 0.723 → 0.738 |
| Approach only | 68,830 | 66.8 | −0.33 | 0.82 | 0.797 → 0.802 |
| Exit only | 65,875 | 65.2 | +0.15 | 0.84 | 0.792 → 0.793 |
| Neither | 98,114 | 128.8 | +1.35 | 0.31 | 0.740 → 0.744 |

On rows with neither count, MAE rises by 1.35, about four seed standard deviations, so it is unlikely to be chance. Why wasn't tested. The GEH < 5 share still rises slightly on those rows, so the extra error is in large misses.

## What this does and doesn't show

- Apart from midblock counts, it shows no gain of 1.21 vehicles an hour (2.6% of the base's error) or more from any group or bundle. One run each can't rule out smaller gains.
- Midblock counts are judged on one run, and their gain is close to the threshold.
- It doesn't show that these things don't affect traffic. The base already has each intersection's location, road network and, where it was counted before, its past volumes, which may carry much of the same information; that wasn't tested.
- Several sources cover only recent years, so many training rows are blank: businesses, floor space, TTC trips and population are each filled on 38% to 49% of all examples.
- Two sources change over time for reasons other than the city itself: part of the growth in OpenStreetMap businesses is better mapping, and floor space jumps by about 15% between the 2016 and 2017 3D Massing models.
- No test set or Confirmation Set label was used.
