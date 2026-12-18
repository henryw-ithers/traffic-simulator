# Milestone 2 part 2b: feature selection

Issue [#52](https://github.com/henryw-ithers/traffic-simulator/issues/52), spec [#40](https://github.com/henryw-ithers/traffic-simulator/issues/40). In progress: this section was written before any part 2b model was scored.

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
