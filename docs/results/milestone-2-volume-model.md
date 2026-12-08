# Milestone 2: Volume Model

> **DRAFT.** Test set numbers are placeholders of the form `{{FINAL: ...}}`. They are filled in from the final tracked run of [`python/configs/lightgbm.yaml`](../../python/configs/lightgbm.yaml) and [`python/configs/baseline.yaml`](../../python/configs/baseline.yaml). Every other number on this page comes from a run already logged in the local MLflow store, or from the logs named beside it.

**Data downloaded:** 2026-12-04. **Produced by:** `traffic-sim examples`, `split`, `train` and `evaluate` (issues [#13](https://github.com/henryw-ithers/traffic-simulator/issues/13) to [#20](https://github.com/henryw-ithers/traffic-simulator/issues/20)). **Final runs:** {{FINAL: MLflow run IDs, LightGBM and baseline}}.

## Headline

**On the headline slice (signalized Study Area intersections, weekday peak hours), the LightGBM Volume Model's median prediction is off by {{FINAL: location test headline MAE, LightGBM}} vehicles per hour on average at intersections it never saw, against {{FINAL: location test headline MAE, baseline}} for the historical-average baseline.**

On the time test set (counts from 2025 onward at intersections it trained on), the headline slice MAE is {{FINAL: time test headline MAE, LightGBM}} against the baseline's {{FINAL: time test headline MAE, baseline}}. The 10th to 90th percentile band holds {{FINAL: location test band coverage, LightGBM}} of location test counts and {{FINAL: time test band coverage, LightGBM}} of time test counts; a well-calibrated band would hold 80%.

## The question

The City counts each intersection for one day every few years. A Turning Movement Count (TMC) gives vehicles per approach and movement (left, through, right) in 15-minute bins, usually for 8 hours. So most intersections, hours and years have no count.

Milestone 3 simulates a Simulation Area in SUMO and needs a turning volume for every junction, movement and hour it simulates. The Volume Model fills that gap ([ADR-0011](../adr/0011-volume-model-and-demand.md)). It predicts the hourly volume for one intersection, approach, movement and hour, with an uncertainty band, and it has two jobs:

1. **Never-counted intersections.** Predict an intersection the City has never counted, or whose counts the model may not use.
2. **Future counts.** Predict today's volume at an intersection last counted years ago.

Each job gets its own held-out test set, and the model has to beat a simple baseline on both.

## Data and examples

The model trains on every TMC in the city from the milestone 1 marts, 1984 to November 2026. `traffic-sim examples` turns them into one example per count, approach, movement and clock hour, with the hour's motor-vehicle volume as the label. Of 3,620,700 hourly rows, 2,689,512 became examples. The rest were dropped, in this order:

| Filter | Rows dropped |
|---|---:|
| Count not matched to a Centreline intersection | 103,824 |
| Partly counted hour (fewer than four 15-minute bins) | 706,848 |
| Taken during a Construction Period | 35,040 |
| Taken before the intersection's current layout | 85,476 |

A **Layout Period** is the span during which an intersection's lanes, turns and signal phasing stayed the same. Counts from an earlier Layout Period describe a road that no longer exists, so they're dropped. Counts with no recorded layout history are kept, with that status as a feature (`layout_history_known`). The layout history covers Eglinton Ave, Yonge St, King St and the Bloor St W cycle tracks (milestone 1).

The 2,689,512 examples cover 28,964 counts at 6,087 intersections. The features describe:

- **when:** hour, day of week, month, year, and whether it's a weekday peak hour (starting 07:00 to 09:00 or 16:00 to 18:00);
- **what:** approach and movement;
- **where:** the highest and lowest road class meeting at the intersection (from the Centreline), leg count, the signal's system and control mode, longitude and latitude;
- **history:** years since the intersection's previous count;
- **network** (issue #20, below): same-street neighbour volume, through-route length and betweenness;
- **previous count** (below): the same movement and hour at the same intersection on its previous count in the same Layout Period, and how long ago.

Intersection IDs and dates are left out, so the model has to generalize from what an intersection is like rather than memorize it.

### The pandemic period

Traffic during COVID-19 was abnormally low, and the counts from those years would pull predictions down. The period starts on 2020-03-17, Ontario's emergency declaration. Henry set its end at 2021-12-31 on 2026-12-04, then moved it to **2022-12-31 on 2026-12-07**: matched repeat counts were still 0.83 to 0.89 of their 2017 to 2019 levels, and ablations ending in 2022 and in 2023 differed only slightly (table below).

Three treatments were compared on validation (2026-12-05, with the period ending 2021-12-31): a `pandemic_period` flag as a feature, halving the weight of pandemic examples in training, and both. Halving the weight won, so in the final model the 247,992 training examples from 2020-03-17 to 2022-12-31 count half. The baseline leaves pandemic counts out of its history altogether.

## The split

The split decides which examples the model may learn from and which it's graded on. Henry made these decisions on 2026-12-04 (D1 to D3 on #13):

- **Location test set:** every example, in every year, at a seeded random **25%** of Study Area intersections. It rehearses job 1: these intersections are never seen in training.
- **Time test set:** every example on or after the **2025-01-01** cut-off at the other Study Area intersections. It rehearses job 2: the model learns from earlier counts at these intersections and predicts the later ones.
- **Validation set:** cut from training data before the cut-off, for every model choice. It rehearses both jobs: every example at a seeded random 10% of the remaining intersections citywide (the unseen half) and every example in 2024 at the others (the next-year half).
- **Training:** everything else before the cut-off, citywide. Counts outside the Study Area from 2025 onward are unused.

The seed is 20261204. `traffic-sim split` wrote the split once to [`reference/split.yaml`](../../python/src/traffic_sim/reference/split.yaml), committed to the repo, and refuses to overwrite it without `--force`. So git history shows the test sets were fixed before any model was tuned. It was redrawn once, on 2026-12-04, with the same seed and shares, because the Study Area was extended that day; at that point only the untuned baseline had been scored.

| Set | Intersections | Counts | Examples |
|---|---:|---:|---:|
| Location test | 689 | 3,102 | 290,988 |
| Time test | 556 | 769 | 129,192 |
| Validation | 1,346 | 3,524 | 391,320 |
| of which, unseen intersections | 508 | | 209,976 |
| of which, 2024 at training intersections | | | 181,344 |
| Training | 4,431 | 20,469 | 1,693,212 |
| Unused | 897 | 1,100 | 184,800 |

These are the current examples' counts; [validation.md](../validation.md) has the counts at the time of the draw.

### Why the test sets stayed locked

Every model and feature choice in this milestone was made on the validation set. Feature selection runs used `train --q50-only`, which fits only the median model, scores only validation and never predicts a test row. The test sets were scored once, by the final LightGBM and baseline runs, after every choice was made. If a test result had changed a choice, the test set would have become a tuning set and its number would overstate how the model does on new data.

## The baseline

The baseline is what a traffic engineer would do without machine learning. For each example it takes the counts before the cut-off at the same intersection, approach, movement and hour, on a weekday or weekend to match, and predicts their median, with their 10th and 90th percentiles as the band. Where the intersection has no history, as at every location test intersection, it falls back to intersections with the same road classes crossing, then to the same road-class group, movement and hour.

It follows the same rules as the model: validation is predicted from training counts only, and the test sets from training and validation counts. On validation its median prediction is off by 102.79 vehicles per hour: 119.53 at unseen intersections and 83.40 on 2024 rows. On the headline slice it's 134.58. Its band holds 76% of validation counts.

## The model

LightGBM is a gradient-boosted decision tree library: it builds trees one at a time, each correcting the errors of those before. With the quantile objective, a model predicts a chosen percentile instead of the mean. Three models are trained, for the 10th, 50th and 90th percentiles (D7 on #13, 2026-12-04). The 50th (q50) is the point prediction, and q10 to q90 is the band. Predictions are sorted per row so q10 ≤ q50 ≤ q90.

- **Early stopping.** Each model adds trees until validation error hasn't improved for 100 rounds, up to 8,000, and keeps the best count. This stops it before it memorizes training data.
- **Refit.** For the test sets, each model is retrained on training and validation together with its best tree count, so the test predictions use every count before the cut-off.
- **Settings:** learning rate 0.1, 63 leaves, at least 50 examples per leaf, 90% of features per tree, L2 regularization 1.0, seed 20261204 with LightGBM's deterministic mode.

Every training run is pinned by a **Model Config** ([ADR-0015](../adr/0015-model-configs.md), D4 on #13): one YAML file naming the model type, features, hyperparameters, quantiles, seed and split file. MLflow logs each run with the config's SHA-256 hash, its parameters, metrics and prediction tables.

## Choosing features

An ablation adds one feature group at a time and keeps it only if validation error improves. The metric is validation q50 MAE (mean absolute error of the median prediction, in vehicles per hour). Henry proposed the issue #20 groups on 2026-12-04:

- **Same-street neighbours:** the volume heading towards this intersection, the same hour, at the nearest counted intersection along the approach's street (within 2 km), from a count dated before the example's, and the distance to it. Neighbours are never location test or validation intersections.
- **Rapid transit:** distance to the nearest subway or LRT station open on the count date. Henry's reasoning: Line 2's stations sit at major crossings.
- **Through-route length:** road class understates streets like Dovercourt Rd, which run unbroken for kilometres. Centreline segments are joined into "strokes" wherever a road carries on at under 45 degrees from straight, whatever its name (the "natural roads" method of Jiang, Zhao and Yin, 2008), across jogs under 80 m. `through_route_km` is the longest stroke through the intersection and `crossing_route_km` the second longest.
- **Betweenness:** the share of shortest routes across the road network that pass through the intersection, weighted by distance and estimated from 1,000 seeded sources.

### Validation q50 MAE by round

| Round | Model Config | Learning rate, round cap | All | Unseen | 2024 | Best round |
|---|---|---|---:|---:|---:|---:|
| 1 | base features | 0.05, 3,000 | 80.49 | 96.03 | 62.50 | 2,994 |
| 1 | + same-street neighbours | | 59.51 | 63.76 | 54.59 | 3,000 |
| 1 | + rapid transit | | 80.72 | 95.30 | 63.84 | 2,999 |
| 1 | + through-route length | | 62.31 | 72.80 | 50.16 | 2,998 |
| 1 | + betweenness | | 73.69 | 88.80 | 56.20 | 2,999 |
| 1 | + all four | | 58.32 | 62.82 | 53.10 | 3,000 |
| 2 | + previous count, base features | 0.05, 3,000 | 87.70 | 117.24 | 53.50 | 2,994 |
| 2 | kept groups | 0.1, 3,000 | 56.94 | 62.32 | 50.71 | 2,999 |
| 2 | kept groups, pandemic to 2022 | | 56.76 | 62.51 | 50.09 | 2,990 |
| 2 | kept groups, pandemic to 2023 | | 56.83 | 62.49 | 50.28 | 2,999 |
| 2 | kept + previous count, mask 0.25 | | 54.43 | 63.62 | 43.79 | 2,152 |
| 3 | kept groups | 0.1, 6,000 | 55.38 | 61.85 | 47.88 | 5,534 |
| 3 | kept + previous count, mask 0.25 | | 54.94 | 63.85 | 44.62 | 2,386 |
| 3 | kept + previous count, mask 0.40 | | 55.34 | 64.45 | 44.79 | 1,172 |
| 4 | kept groups | 0.1, 8,000 | 55.12 | 61.64 | 47.56 | 5,775 |
| 4 | kept + previous count, mask 0.25 | | **54.23** | 62.93 | **44.16** | 3,776 |
| | Final: kept + previous count, mask 0.25, pandemic to 2022 | 0.1, 8,000 | {{FINAL: validation q50 MAE, all}} | {{FINAL: validation q50 MAE, unseen}} | {{FINAL: validation q50 MAE, 2024}} | {{FINAL: best iterations q10 / q50 / q90}} |

*Unseen* is validation rows at the 508 validation intersections; *2024* is validation rows at training intersections. Each round's Model Configs are in [`python/configs/ablation/`](../../python/configs/ablation/), and the runs in `data/ablation20.log` (round 1), `data/phase3.log` (round 2), `data/phase4.log` (round 3) and `data/phase5.log` (round 4). Rounds 1 to 4 ran with the pandemic period ending 2021-12-31, the default at the time. Between rounds, the examples changed: round 3 blanked history at validation intersections (below), and round 4 rebuilt the examples with the continuations file and the layout-aware previous count. Compare rows within a round, not across rounds.

The earlier pandemic ablation (2026-12-05, base features, learning rate 0.05) scored 81.69 for the flag, **81.02 for halving the weight** and 81.57 for both.

**What the ablation kept.** Same-street neighbours, through-route length and betweenness each improved validation, and were kept together (2026-12-06). Rapid transit made it slightly worse (80.72 against 80.49) and was dropped: road class and the network features already carry what station proximity says about major crossings. The neighbour feature helped most, cutting error at unseen intersections by a third: a count a few blocks along the same street says a lot about this one.

### Through-route sanity check

A validation score can reward a feature for the wrong reason, so Henry set a second test from local knowledge (2026-12-04, revised 2026-12-06): streets he knows carry through traffic should rank high on the through-route measures against other streets of the same road class, and streets whose traffic disperses should rank low. A measure that ranks them wrongly is wrong, whatever its validation score. [`scripts/through_route_check.py`](../../python/scripts/through_route_check.py) reports each one's percentile within its road class.

The check, run on 2026-12-06 before the continuations file existed (`data/corridors3.txt`):

| Route | Expect | Road class | One stroke? | Stroke km | Stroke pct | Betweenness pct |
|---|---|---|---|---:|---:|---:|
| Dovercourt Rd / Oakwood Ave | high | Minor Arterial | yes | 9.0 | 73 | 34 |
| Jameson Ave / Lansdowne Ave | high | Minor Arterial | yes | 6.3 | 65 | 31 |
| Howard Park Ave / Dundas St W | high | Minor Arterial | yes | 31.1 | 95 | 83 |
| Dupont St / Dundas St W | high | Major Arterial | no | 6.2 | 13 | 61 |
| Avenue Rd / Queen's Park / University Ave | high | Major Arterial | yes | 3.7 | 6 | 22 |
| Spadina Ave / Spadina Rd | high | Major Arterial | yes | 2.7 | 2 | 27 |
| Carlton St / College St | high | Major Arterial | yes | 19.2 | 51 | 29 |
| Queen St W / The Queensway | high | Major Arterial | yes | 26.1 | 64 | 70 |
| King St W / Roncesvalles Ave | high | Major Arterial | yes | 36.4 | 93 | 11 |
| Dundas St W / Roncesvalles Ave | high | Minor Arterial | yes | 30.5 | 93 | 83 |
| Bloor St E / Prince Edward Viaduct / Danforth Ave | high | Major Arterial | yes | 28.2 | 73 | 98 |
| Laird Dr / Leaside Bridge / Millwood Rd | high | Major Arterial | yes | 6.3 | 13 | 79 |
| Front St E / Wellington St E | high | Minor Arterial | yes | 4.4 | 43 | 32 |
| Chaplin Cres / Davisville Ave | high | Collector | yes | 4.7 | 86 | 92 |
| Brentcliffe Rd / Broadway Ave | high | Collector | no | 1.2 | 21 | 64 |
| Jarvis St / Mount Pleasant Rd | high | Major Arterial | no | 3.2 | 5 | 32 |
| Annette St / Dundas St W | low | Minor Arterial | no | 5.0 | 56 | 74 |
| Parkside Dr / Keele St | low | Major Arterial | yes | 17.9 | 37 | 9 |
| South Kingsway / The Queensway | low | Major Arterial | no | 2.3 | 1 | 40 |

The strokes join most of the jogging routes the issue named, and the length measure ranks long minor arterials high. Short major-arterial routes such as Spadina and University rank low on length because they end at the lake or at Bloor St, though they carry heavy traffic; betweenness ranks them only a little higher. Parkside Dr is a case Henry raised on 2026-12-06: it joins Keele St geometrically, but its traffic disperses to Howard Park Ave, Bloor St and Garden Ave, so he moved it to the should-rank-lower group. Betweenness does rank it low (9th percentile).

Two failures were geometry, not data. At Dupont St, Annette St and Dundas St W, Dupont's end is straightest against Annette, so the strokes paired them, though westbound Dupont carries straight on to Dundas St W. At Jarvis St, Mount Pleasant Rd leaves 46 degrees off straight, just over the limit. These went into [`reference/continuations.yaml`](../../python/src/traffic_sim/reference/continuations.yaml), a short hand-kept file of through movements the geometry gets wrong, each with its source (Henry, 2026-12-06, local knowledge). The strokes apply it after the geometric pairing. A 60-degree merge rule was also added: a road end left unpaired merges into the straightest stroke there. Round 4 used both.

{{FINAL: corridor check rerun with continuations.yaml (Dupont St / Dundas St W and Jarvis St / Mount Pleasant Rd joined?)}}

Brentcliffe Rd / Broadway Ave was dropped from the list on 2026-12-07 (Henry: not significant), along with Eastern Ave Diversion / Richmond St and Dupont St / Davenport Rd on 2026-12-06 (unsure).

### The previous count and a train/serve skew

The most direct evidence for an intersection's volume is its own earlier count. Henry approved a lag feature for the ablation on 2026-12-06: the volume for the same approach, movement and hour on the intersection's latest count strictly before this one, and how many years before.

Added to the base features, it made validation worse overall (80.49 to 87.70). Splitting validation in two showed why. On 2024 rows at training intersections it helped (62.50 to 53.50). At unseen intersections it hurt badly (96.03 to 117.24). The model had learned to lean on the previous count, which is present for most training examples, and at unseen intersections it's always missing. This is **train/serve skew**: the inputs the model sees in use differ systematically from those it trained on.

The fix is the **history mask**. At a seeded 25% of training intersections (about the location test share), the history columns are blanked for every example, so the model also learns to predict without them. A further leak in the same direction was closed in round 3: `years_since_last_count` had still been filled in at validation intersections, which made the unseen half of validation easier than the location test. Validation intersections now have every history column blanked, as location test intersections do. A mask of 0.25 beat 0.40 (round 3).

The previous count also has to describe today's road. From round 4 it comes only from a count in the same Layout Period and not during a Construction Period. This left 58.9% of examples with a previous count (59.1% before).

### One model, with the layout-aware previous count

After round 4, the two candidates traded off the two jobs:

| Round 4, validation q50 MAE | All | Unseen | 2024 |
|---|---:|---:|---:|
| Kept groups, no previous count | 55.12 | **61.64** | 47.56 |
| Kept groups + previous count, mask 0.25 | **54.23** | 62.93 | **44.16** |

The previous count helps the next-year job by 3.4 vehicles per hour and costs the unseen job 1.3. Two separate models, one per job, would have taken the best of each. **Henry chose one model, with the layout-aware previous count and the 0.25 history mask (2026-12-07)**: one model to maintain and to explain, and the mask means it still learns the never-counted case. That's [`configs/lightgbm.yaml`](../../python/configs/lightgbm.yaml), with the pandemic period ending 2022-12-31.

## Leak audit

A feature leaks if it carries information the model couldn't have at prediction time, such as a count from after the example's date. Leaks make validation and test scores look better than real use. [`scripts/leak_audit.py`](../../python/scripts/leak_audit.py) checks the final examples and Model Config (`data/final_audit.log`, 2026-12-07):

| Check | Result |
|---|---|
| Neighbour volume from a count on or after the example's date, or with no source date | 0 rows |
| Previous count from a count on or after the example's date, or with no source date | 0 rows |
| Neighbour taken from a location test or validation intersection | 0 rows |
| Previous count present at a location test or validation intersection | 0 rows |
| Location test rows with any history column at prediction time | 0 of 290,988 (232,248 before blanking) |
| Validation-intersection rows with any history column at prediction time | 0 of 219,888 (178,680 before blanking) |
| Validation 2024 rows with history (kept on purpose: they rehearse the time test) | 156,084 of 181,344 |
| Training rows blanked by the history mask | 332,556 of 1,693,212 |

Of the 2,689,512 examples, 1,722,513 have a same-street neighbour and 1,584,252 a previous count. All checks pass. Fixture tests at the `examples` and `train` seams check the same rules on hand-made data.

## Results

{{FINAL: results tables, one per test set (location test, time test), rows: all, headline (signalized, peak), never counted, peak and off-peak, arterial / collector / local, years since last count (0-3, 3-6, 6-11, 11+, never counted); columns: n, then MAE, GEH < 5 share and band coverage for the baseline and for LightGBM}}

GEH is the traffic engineer's standard fit statistic for hourly flows, √(2(m − c)² / (m + c)) for model m and count c; a GEH under 5 is the usual "good match" threshold.

{{FINAL: two or three sentences reading the tables: where the model beats the baseline most and least, by test set and slice}}

### Band coverage

{{FINAL: band coverage by test set and slice, and whether the band is too narrow or too wide against the 80% it targets}}

### Feature importance

Permutation importance shuffles one feature at a time on the validation set and measures how much the q50 model's MAE rises. A feature the model relies on raises it a lot.

{{FINAL: permutation importance table from data/final_lightgbm/importance.parquet, top features with mean MAE increase and standard deviation}}

### Finer-than-hourly bins

ADR-0011 asks whether bins finer than an hour are worth it. This milestone didn't test them: the examples aggregate the City's 15-minute bins to hours, and every number above is hourly. SUMO demand and signal timing do care about peaking within the hour, so the question is carried to milestone 3 as item 7 of [#23](https://github.com/henryw-ithers/traffic-simulator/issues/23): either split each predicted hour by 15-minute shares learned from the counts (a peak hour factor), or predict 15-minute volumes directly.

## Limitations

- **Some features describe today, not the count date.** Road classes, signal system and control mode come from today's Centreline and signals list, so a 1995 count is described by the 2026 intersection. The through-route and betweenness features use today's Centreline for every year; the network is close to static, but a large rebuild changes connectivity. The planned OpenStreetMap lane features show only today's layout too (see what's next).
- **Betweenness is by distance.** Shortest routes are measured in metres, not travel time, so fast arterials aren't favoured over parallel local streets. That may be why King St W and Parkside Dr score low on it. Travel-time betweenness is a candidate in #23.
- **Earlier rounds hit the round cap.** In rounds 1 and 2 almost every model was still improving when it reached the cap of 3,000 rounds. Those comparisons are at a fixed training budget, not at convergence, so small differences between groups there are uncertain. Rounds 3 and 4 raised the cap and stopped early.
- **The validation set was reused.** The same validation set chose the features, the pandemic treatment, the history mask share and the round cap, and does early stopping for every model. Validation scores are therefore optimistic. The test set scores above are the honest ones; neither test set was used for any choice.
- **Pandemic handling is a judgment.** The window end (2022-12-31) is Henry's call from repeat counts, and the 0.5 weight was chosen on validation with the window ending 2021-12-31.
- **Layout history is partial.** Only intersections in the layout history file can have counts dropped for being before the current layout, or a previous count limited to the same Layout Period. Elsewhere an old count is assumed to describe today's road (milestone 1's `layout_assumed`).
- **Some time test rows are predicted as never counted.** 9,912 time test rows sit at 52 validation intersections in the Study Area. Their history is blanked, as at every validation intersection, so the model predicts them without their earlier counts, though the refit trained on those counts. This makes the time test score slightly pessimistic.
- **Uncounted hours aren't filled.** Filling the hours a count missed on its own day was left out of milestone 2 (D5 on #13).
- **Counts measure throughput.** At saturated intersections a count is capped by capacity, not by demand, and the model learns that cap.

## What's next

[Issue #23](https://github.com/henryw-ithers/traffic-simulator/issues/23) collects the next feature rounds, each one an ablation group chosen on validation as in #20. Henry's priorities (2026-12-07):

- **Lanes first.** Lane and turn-lane counts from OpenStreetMap, today's values blanked before a recorded layout change; then effective lanes by hour, since on-street parking takes a lane outside rush-hour restrictions. The same round adds one-way streets and turn restrictions, point-in-time where possible.
- **Trip generators**, ranked on one scale of estimated daily vehicle trips (Yorkdale weighs far more than a small mall), combined as a distance-decayed sum; residential density with where buildings' driveways and garages enter the street, entrances and exits separately; public parking; and event days at the downtown stadiums and arenas.
- **Network and history features:** travel-time betweenness, TTC surface route frequency, street-level averages, a growth-adjusted previous count from nearby intersections, and holidays and the school calendar.

New data sources each need Henry's sign-off and a licence check first. Milestone 3 can also feed back into the Volume Model: fitting SUMO routes to the predictions forces vehicles leaving one intersection to arrive at the next, and where the fit can't match a prediction it flags a likely error; capacity checks show where predictions exceed what a movement can carry.

## Reproducing

From `python/`:

```bash
uv run traffic-sim examples
uv run traffic-sim train configs/baseline.yaml
uv run traffic-sim train configs/lightgbm.yaml
uv run python scripts/leak_audit.py ../data/examples/examples.parquet configs/lightgbm.yaml
uv run python scripts/through_route_check.py
```

`traffic-sim split` isn't rerun: the split is frozen in `reference/split.yaml`. Ablation configs run with `train --q50-only`. Runs are logged to the MLflow store in `data/mlflow/`.

Contains information licensed under the Open Government Licence - Toronto.
