# Milestone 2 part 2b: feature selection

Issue [#52](https://github.com/henryw-ithers/traffic-simulator/issues/52), spec [#40](https://github.com/henryw-ithers/traffic-simulator/issues/40). In progress: the keep rule was written before any part 2b model was scored, and the thresholds below were fixed before any feature group was trained.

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
