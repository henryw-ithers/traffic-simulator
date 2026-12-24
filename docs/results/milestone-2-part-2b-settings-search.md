# Milestone 2 part 2b: settings search

Issue [#53](https://github.com/henryw-ithers/traffic-simulator/issues/53), spec [#40](https://github.com/henryw-ithers/traffic-simulator/issues/40), method in [ADR-0018](../adr/0018-optuna-settings-search.md). Each of the three quantile models (q10, q50, q90) was searched on its own, each search on Henry's go, on the 42 features kept by #52 and #56 (part 2a's 36 plus the six midblock columns). No test set or Confirmation Set label was used.

## Result

**The searched settings lower median MAE from 46.08 to 43.93 vehicles an hour (4.7%)**, and improve every other validation measure, against part 2a's settings on the same features, code and seed:

| Validation measure | Part 2a's settings | Searched settings | Change |
|---|---|---|---|
| Median MAE, all rows | 46.08 | **43.93** | −2.15 |
| Median MAE, never-seen intersections | 55.86 | **52.96** | −2.90 |
| Median MAE, 2024 rows at counted intersections | 33.40 | **32.23** | −1.17 |
| GEH < 5 share | 0.762 | **0.771** | +0.009 |
| q10 pinball loss (vehicles) | 8.76 | **8.65** | −1.3% |
| q90 pinball loss (vehicles) | 14.88 | **14.69** | −1.3% |
| Band coverage (q10 to q90) | 0.722 | 0.726 | +0.004 |
| Average band width (vehicles) | 122.3 | 117.2 | −4.2% |

Runs: part 2a's settings `python/configs/ablation/lightgbm_part2b_search_base.yaml` (MLflow ec3edda1), searched settings `python/configs/lightgbm_part2b_searched.yaml` (MLflow 9379211d), both trained 2026-12-24. The band is narrower and covers slightly more counts, but still well short of 80% (77.1% at intersections counted before, 69.8% at never-counted ones); widening it is #54's calibration.

The median's gain is about three noise widths (0.73, from #52). It was chosen as the best of 41 tries on the same validation rows, so it is a little optimistic; the test sets in #54 give the unbiased number.

## The three searches

| | q50 | q10 | q90 |
|---|---|---|---|
| Budget | 24 h | 12 h | 12 h |
| Search seed | 20261219 | 20261222 | 20261223 |
| Tries finished | 41 | 23 | 34 |
| Tries stopped early (pruned) | 0 | 6 | 0 |
| Pruning point (rounds at learning rate 0.1) | 500 | 2,000 | none |
| Winning try | 40 | 21 | 33 |
| Winner's validation pinball loss (square roots) | 0.98733 | 0.42960 | 0.57090 |
| Winner's best round | 3,313 | 2,589 | 350 |

Each search ends with one try stopped by the time budget, as designed. Settings files: `python/configs/search/lightgbm_part2b_q{50,10,90}.yaml`; studies in `data/searches/`.

**Pruning points.** The first 10 tries of each search ran uncut. The pruning point is the earliest candidate round (250, 500, 1,000, 2,000) where those tries' losses rank them like their final losses (Spearman correlation at least 0.9). q50 settled at 500 rounds, but no later try was poor enough to be stopped. q10 settled at 2,000 (0.915) and stopped 6 tries. q90 never settled (correlations 0.27, 0.41, 0.62 and 0.27), so every try ran to the end.

## Winning settings

| Setting | Part 2a | q50 (try 40) | q10 (try 21) | q90 (try 33) |
|---|---|---|---|---|
| Leaves per tree | 63 | 226 | 49 | 239 |
| Minimum rows per leaf | 50 | 77 | 521 | 160 |
| Features per tree | 0.9 | 0.58 | 0.87 | 0.62 |
| Rows per tree | all | 0.73 | 0.74 | 0.61 |
| L2 penalty | 1.0 | 5.6 | 3.9 | 0.002 |
| L1 penalty | none | 8.9 | 0.006 | 0.001 |
| Learning rate | 0.1 | 0.055 | 0.056 | 0.052 |

The median and high models prefer large trees and the low model small ones built from many rows. The q90 model's validation loss is lowest near round 350 to 500 and rises steadily after; early stopping picks round 350.

**Reproducibility.** Retrained from the combined config, each model stopped at the same round as its search try, and median MAE came out at 43.93 against the try's 43.95. The small difference is the row-wise sort that keeps q10 ≤ q50 ≤ q90 when all three are trained together (it swapped the median on 3.6% of validation rows with part 2a's settings); a single-quantile try has no sort.

## What this does and doesn't show

- The searched gains are measured on the validation rows the searches chose by, so they are slightly optimistic.
- The searches measure each quantile alone; the q10 and q90 gains are from the combined runs, in vehicles, after sorting.
- The search saves pinball loss in square roots, which can't be recomputed exactly from the saved predictions (they are clipped at 0 and sorted), so the q10 and q90 comparisons use the two combined runs, not the search scores.
- Cost: the searched config takes 2.6 hours to train all three models, against 2.0 hours for part 2a's settings.
