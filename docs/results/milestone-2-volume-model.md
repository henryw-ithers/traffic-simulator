# Milestone 2: Volume Model

**Data downloaded:** 2026-12-04. **Produced by:** `traffic-sim examples`, `split`, `train` and `evaluate` (issues [#13](https://github.com/henryw-ithers/traffic-simulator/issues/13) to [#20](https://github.com/henryw-ithers/traffic-simulator/issues/20)). **Final runs:** [`configs/lightgbm.yaml`](../../python/configs/lightgbm.yaml) as MLflow run `2b6d288554824f119e4184e6b2599860` and [`configs/baseline.yaml`](../../python/configs/baseline.yaml) as `828d27c89e564e468b14d4322a04f512`, in the local store `data/mlflow/`; every number on this page comes from those runs or from the logs named beside it.

## Headline

**On the headline slice (signalized Study Area intersections, weekday peak hours), the LightGBM Volume Model's median prediction is off by 89.37 vehicles per hour on average at intersections it never saw, against 152.95 for the historical-average baseline, which predicts the median of matching past counts.**

On the time test set (counts from 2025 onward at intersections it trained on), the headline slice MAE is 42.44 against the baseline's 70.92. The 10th to 90th percentile band holds 75% of location test counts and 81% of time test counts; a well-calibrated band would hold 80%.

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

Traffic during COVID-19 was abnormally low, and the counts from those years would pull predictions down. The period starts on 2020-03-17, Ontario's emergency declaration. Henry set its end at 2021-12-31 on 2026-12-04, then moved it to **2022-12-31 on 2026-12-07**: matched repeat counts were still 0.82 to 0.91 of their 2017 to 2019 levels from 2020 to 2023, and 0.88 to 0.95 in 2024, and ablations ending in 2022 and in 2023 differed only slightly (table below).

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

The historical median baseline is what a traffic engineer would do without machine learning. For each example it takes the counts before the cut-off at the same intersection, approach, movement and hour, on a weekday or weekend to match, and predicts their median, with their 10th and 90th percentiles as the band. Where the intersection has no history, as at every location test intersection, it falls back to intersections with the same road classes crossing, then to the same road-class group, movement and hour.

It predicts the median, not the mean, of the matching counts: **Henry decided on 2026-12-08 that the baseline keeps the median.**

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
| | Final: kept + previous count, mask 0.25, pandemic to 2022 | 0.1, 8,000 | 55.45 | 64.33 | 45.17 | 104 / 1,233 / 935 |

*Unseen* is validation rows at the 508 validation intersections; *2024* is validation rows at training intersections. Each round's Model Configs are in [`python/configs/ablation/`](../../python/configs/ablation/), and the runs in `data/ablation20.log` (round 1), `data/phase3.log` (round 2), `data/phase4.log` (round 3) and `data/phase5.log` (round 4). Rounds 1 to 4 ran with the pandemic period ending 2021-12-31, the default at the time. Between rounds, the examples changed: round 3 blanked history at validation intersections (below), and round 4 rebuilt the examples with the continuations file and the layout-aware previous count. Compare rows within a round, not across rounds.

The final row is the full run: three quantile models, their predictions sorted per row, and the pandemic period ending 2022-12-31. Its validation median error is 1.2 vehicles per hour worse than round 4's matching row (55.45 against 54.23), and its q50 model stopped at 1,233 rounds rather than 3,776. Two things changed between them, the pandemic end and the sorting, and this milestone doesn't separate them. A `--q50-only` run of the final config would. The best rounds are 104 for q10, 1,233 for q50 and 935 for q90.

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

Rerun with the continuations file and the merge rule (`data/final_corridors.txt`, 2026-12-08), both now join into one stroke:

| Route | Expect | Road class | One stroke? | Stroke km | Stroke pct | Betweenness pct |
|---|---|---|---|---:|---:|---:|
| Dupont St / Dundas St W | high | Major Arterial | yes | 8.5 | 14 | 61 |
| Jarvis St / Mount Pleasant Rd | high | Major Arterial | yes | 9.7 | 16 | 32 |

Joining didn't lift them far: they still rank in the bottom fifth of major arterials by stroke length, because major arterials in the Study Area mostly run much longer. The other rows barely moved. The largest changes are Dundas St W / Roncesvalles Ave (30.5 to 23.3 km, 93rd to 88th percentile) and King St W / Roncesvalles Ave (36.4 to 37.7 km). Brentcliffe Rd / Broadway Ave still doesn't join, and Annette St / Dundas St W and South Kingsway / The Queensway, both expected low, stay unjoined, as they should.

Brentcliffe Rd / Broadway Ave was dropped from the list on 2026-12-07 (Henry: not significant), along with Eastern Ave Diversion / Richmond St and Dupont St / Davenport Rd on 2026-12-06 (unsure). The script's list caught up in part 2 (#28), which also added Parliament St / Bloor St E / Prince Edward Viaduct / Danforth Ave (Henry, 2026-12-08: a through route northbound only); the table above predates both changes, and the check is rerun on part 2's turn-graph features.

### The previous count and a train/serve skew

The most direct evidence for an intersection's volume is its own earlier count. Henry approved a lag feature for the ablation on 2026-12-06: the volume for the same approach, movement and hour on the intersection's latest count strictly before this one, and how many years before.

Added to the base features, it made validation worse overall (80.49 to 87.70). Splitting validation in two showed why. On 2024 rows at training intersections it helped (62.50 to 53.50). At unseen intersections it hurt badly (96.03 to 117.24). The model had learned to lean on the previous count, which is present for most training examples, and at unseen intersections it's always missing. This is **train/serve skew**: the inputs the model sees in use differ systematically from those it trained on.

The fix is the **history mask**. At a seeded 25% of training intersections (about the location test share), the history columns are blanked for every example, so the model also learns to predict without them. A further leak in the same direction was closed in round 3: `years_since_last_count` had still been filled in at validation intersections, which made the unseen half of validation easier than the location test. Validation intersections now have every history column blanked when choosing the model, as location test intersections do. The refit for the test sets learns from validation's counts, so there validation intersections keep their history (see the leak audit). A mask of 0.25 beat 0.40 (round 3).

The previous count also has to describe today's road. From round 4 it comes only from a count in the same Layout Period and not during a Construction Period. This left 58.9% of examples with a previous count (59.1% before), counting it as missing at validation intersections, as in round 4. The final examples keep it there for the refit: 65.5% (1,761,240) have one.

### One model, with the layout-aware previous count

After round 4, the two candidates traded off the two jobs:

| Round 4, validation q50 MAE | All | Unseen | 2024 |
|---|---:|---:|---:|
| Kept groups, no previous count | 55.12 | **61.64** | 47.56 |
| Kept groups + previous count, mask 0.25 | **54.23** | 62.93 | **44.16** |

The previous count helps the next-year job by 3.4 vehicles per hour and costs the unseen job 1.3. Two separate models, one per job, would have taken the best of each. **Henry chose one model, with the layout-aware previous count and the 0.25 history mask (2026-12-07)**: one model to maintain and to explain, and the mask means it still learns the never-counted case. That's [`configs/lightgbm.yaml`](../../python/configs/lightgbm.yaml), with the pandemic period ending 2022-12-31.

## Leak audit

A feature leaks if it carries information the model couldn't have at prediction time, such as a count from after the example's date. Leaks make validation and test scores look better than real use. [`scripts/leak_audit.py`](../../python/scripts/leak_audit.py) checks the final examples and Model Config at both stages of training: selection, which fits on training and predicts validation, and the refit, which fits on training and validation and predicts the test sets (`data/final_audit3.log`, 2026-12-07):

| Check | Result |
|---|---|
| Neighbour volume from a count on or after the example's date, or with no source date | 0 rows |
| Previous count from a count on or after the example's date, or with no source date | 0 rows |
| Neighbour taken from a location test or validation intersection | 0 rows |
| Previous count present at a location test intersection | 0 rows |
| Selection: location test rows with any history column at prediction time | 0 of 290,988 (232,248 before blanking) |
| Selection: validation-intersection rows with any history column at prediction time | 0 of 219,888 (178,680 before blanking) |
| Selection: validation 2024 rows with history (kept on purpose: they rehearse the time test) | 156,084 of 181,344 |
| Selection: training rows blanked by the history mask | 332,556 of 1,693,212 |
| Refit: location test rows with any history column at prediction time | 0 of 290,988 |
| Refit: time test rows with history (kept on purpose), of which at validation intersections | 115,248 of 129,192; 9,912 of 9,912 |
| Refit: training and validation rows blanked by the history mask | 414,924 of 2,084,532 |

Of the 2,689,512 examples, 1,722,513 have a same-street neighbour and 1,761,240 a previous count. All checks pass. Fixture tests at the `examples` and `train` seams check the same rules on hand-made data.

Writing this page caught one error before any test number was read. 9,912 time test rows sit at 52 validation intersections in the Study Area. The first final run blanked their history at test time too, as if they'd never been counted, though the refit trains on those intersections' earlier counts. That run was stopped and its output deleted unread. Now validation intersections are blanked only when choosing the model; in the refit they're ordinary counted intersections. On those 9,912 rows the final model's error is 32.35 against the baseline's 65.89.

## Results

MAE is in vehicles per hour, for the median prediction. Band coverage is the share of counts inside the 10th to 90th percentile band.

**Location test** (intersections never seen in training; every row is never counted):

| Slice | n | MAE, baseline | MAE, LightGBM | GEH < 5, baseline | GEH < 5, LightGBM | Band coverage, baseline | Band coverage, LightGBM |
|---|---:|---:|---:|---:|---:|---:|---:|
| All | 290,988 | 108.65 | 61.00 | 46% | 60% | 87% | 75% |
| Headline (signalized, peak) | 78,156 | 152.95 | 89.37 | 36% | 50% | 87% | 73% |
| Peak | 116,712 | 128.05 | 71.75 | 43% | 57% | 88% | 76% |
| Off-peak | 174,276 | 95.65 | 53.80 | 48% | 62% | 86% | 75% |
| Arterial | 248,136 | 123.11 | 68.07 | 42% | 58% | 86% | 74% |
| Collector | 22,872 | 34.20 | 27.16 | 61% | 72% | 90% | 79% |
| Local | 19,980 | 14.28 | 11.94 | 80% | 81% | 85% | 84% |

**Time test** (counts from 2025 onward at intersections seen in training; years since the intersection's previous count, any count):

| Slice | n | MAE, baseline | MAE, LightGBM | GEH < 5, baseline | GEH < 5, LightGBM | Band coverage, baseline | Band coverage, LightGBM |
|---|---:|---:|---:|---:|---:|---:|---:|
| All | 129,192 | 60.20 | 32.10 | 67% | 81% | 64% | 81% |
| Headline (signalized, peak) | 28,008 | 70.92 | 42.44 | 65% | 77% | 62% | 80% |
| Peak | 48,456 | 64.07 | 36.65 | 66% | 78% | 65% | 81% |
| Off-peak | 80,736 | 57.88 | 29.37 | 67% | 83% | 63% | 81% |
| Arterial | 105,840 | 69.58 | 35.82 | 65% | 81% | 63% | 80% |
| Collector | 9,744 | 24.58 | 19.94 | 73% | 80% | 63% | 81% |
| Local | 13,608 | 12.75 | 11.87 | 82% | 84% | 70% | 84% |
| 0 to 3 years since last count | 65,352 | 55.42 | 27.01 | 70% | 87% | 54% | 81% |
| 3 to 6 years | 26,040 | 74.40 | 44.03 | 61% | 73% | 72% | 80% |
| 6 to 11 years | 13,776 | 64.35 | 35.72 | 67% | 78% | 70% | 81% |
| 11 years or more | 10,080 | 66.94 | 39.69 | 66% | 76% | 68% | 82% |
| No earlier count | 13,944 | 47.14 | 24.63 | 65% | 76% | 85% | 84% |

GEH is the traffic engineer's standard fit statistic for hourly flows, √(2(m − c)² / (m + c)) for model m and count c; a GEH under 5 is the usual "good match" threshold.

LightGBM beats the baseline on every slice of both test sets. It gains most where volumes are large. On arterials it cuts the baseline's error by 45% on the location test and 49% on the time test; on the headline slice, by 42% and 40%. It gains least on local streets (14.28 to 11.94 on the location test, 12.75 to 11.87 on the time test), where volumes are small and the baseline's road-class fallback already does about as well. On the time test, its error is lowest within 3 years of the previous count (27.01) and highest at 3 to 6 years (44.03), not at the oldest counts.

About one time test row in ten comes from a repeat count: 12,432 rows (9.6%) have a previous count under 18 days old. Their MAE is 20.85. Without them the time test MAE would be about 33.3 rather than 32.10, so repeat counts help, but they don't drive the result.

### Band coverage

The band targets 80%. On the time test, LightGBM's band is close to it on every slice (80% to 84%). At never-counted intersections it's too narrow: 75% overall and 73% on the headline slice, with arterials lowest (74%). Validation showed the same pattern: 80% on its 2024 half and 78% at its unseen intersections. So the band understates the uncertainty at intersections nobody has counted. The q10 model also stopped after only 104 rounds; part 2 checked whether that was the reason (below), and it isn't.

The baseline's band errs the other way on each set. At never-counted intersections it pools many similar intersections and is too wide (87%). On the time test it spans the few previous counts at the same intersection and is too narrow (64%, and 54% within 3 years of the previous count).

#### The q10 early stop (diagnosed 2026-12-09, #28)

Early stopping keeps adding trees while the validation loss improves and stops once it hasn't improved for 100 rounds. For q10 the loss is the pinball loss at the 10th percentile: it charges 0.9 for each vehicle a prediction is too high and 0.1 for each vehicle too low, so its best value is reached by a prediction that 10% of volumes fall below. The question was whether q10 stopped at 104 rounds because of a configuration problem, and whether more rounds would widen the band.

The selection fit was rerun exactly as the final config runs it (same examples, split, weights and parameters), on validation only, recording the validation loss after every round (a one-off script, since removed because it no longer matches training; it is at [`python/scripts/q10_early_stop.py`](https://github.com/henryw-ithers/traffic-simulator/blob/bea14e9/python/scripts/q10_early_stop.py) in commit bea14e9). It reproduces the stop at 104 rounds. The loss there is a local low point, not the end of learning: it rises from 11.61 to 11.73 over the next 60 rounds, then falls again, too late for a patience of 100. With a patience of 500 the same fit runs to 1,924 rounds and lowers the validation loss by 13% (11.61 to 10.15).

But the longer model is a worse low edge for the band. The share of validation volumes below q10, which should be 10%:

| q10 rounds | Validation loss | All validation | Unseen intersections | 2024 half |
|---|---|---|---|---|
| 104 (as shipped) | 11.61 | 9.9% | 10.4% | 9.4% |
| 1,924 (patience 500) | 10.15 | 17.0% | 18.1% | 15.8% |

The longer model's q10 sits higher and closer to the typical volume, so almost twice as many volumes fall below it; at never-counted intersections the band would lose about 8 points of coverage. So the stop at 104 rounds isn't the cause of the narrow band, and the q10 configuration is left as it is (no fix applied).

The shortfall at never-counted intersections comes from elsewhere. At validation's unseen intersections, 12.5% of volumes are above q90 (target 10%), and of the 10.4% below q10, 7.5 points are movements with a volume of zero, mostly on arterials: movements nobody made that hour, such as banned turns. Part 2's turn-restriction and one-way groups may help with the second; whether to calibrate the band directly is Henry's call.

### Feature importance

Permutation importance shuffles one feature at a time on the validation set and measures how much the q50 model's MAE rises. A feature the model relies on raises it a lot.

MAE increase is in vehicles per hour, the mean of 5 shuffles of 100,000 validation rows. The top 12 of 24 features:

| Feature | MAE increase | Standard deviation |
|---|---:|---:|
| `movement` | 71.21 | 0.16 |
| `street_neighbour_volume` | 48.12 | 0.47 |
| `last_volume` | 38.69 | 0.42 |
| `lowest_road_class` | 4.27 | 0.08 |
| `control_mode` | 3.68 | 0.03 |
| `hour` | 1.91 | 0.05 |
| `highest_road_class` | 1.82 | 0.07 |
| `latitude` | 1.26 | 0.05 |
| `approach` | 1.24 | 0.02 |
| `longitude` | 1.11 | 0.02 |
| `leg_count` | 1.01 | 0.04 |
| `through_route_km` | 0.84 | 0.02 |

Movement matters most: a through movement carries far more than a turn. Next come the same-street neighbour volume and the previous count. The previous count's importance comes from validation's 2024 half, since it's blanked at the unseen half. Five features score slightly below zero (`signal_system`, `years_since_last_count`, `road_class_group`, `month`, `layout_history_known`, from -0.13 to -0.58): shuffling them doesn't hurt, so the model gets what they carry from other features.

### Finer-than-hourly bins

ADR-0011 asks whether bins finer than an hour are worth it. This milestone didn't test them: the examples aggregate the City's 15-minute bins to hours, and every number above is hourly. SUMO demand and signal timing do care about peaking within the hour, so the question is carried to milestone 3 as item 7 of [#23](https://github.com/henryw-ithers/traffic-simulator/issues/23): either split each predicted hour by 15-minute shares learned from the counts (a peak hour factor), or predict 15-minute volumes directly.

## Limitations

- **Some features describe today, not the count date.** Road classes, signal system and control mode come from today's Centreline and signals list, so a 1995 count is described by the 2026 intersection. The through-route and betweenness features use today's Centreline for every year; the network is close to static, but a large rebuild changes connectivity. The planned OpenStreetMap lane features show only today's layout too (see what's next).
- **Betweenness is by distance.** Shortest routes are measured in metres, not travel time, so fast arterials aren't favoured over parallel local streets. That may be why King St W and Parkside Dr score low on it. Travel-time betweenness is a candidate in #23.
- **Earlier rounds hit the round cap.** In rounds 1 and 2 almost every model was still improving when it reached the cap of 3,000 rounds. Those comparisons are at a fixed training budget, not at convergence, so small differences between groups there are uncertain. Rounds 3 and 4 raised the cap and stopped early.
- **The validation set was reused.** The same validation set chose the features, the pandemic treatment, the history mask share and the round cap, and does early stopping for every model. Validation scores are therefore optimistic. The test set scores above are the honest ones; neither test set was used for any choice.
- **Pandemic handling is a judgment.** The window end (2022-12-31) is Henry's call from repeat counts, and the 0.5 weight was chosen on validation with the window ending 2021-12-31.
- **Layout history is partial.** Only intersections in the layout history file can have counts dropped for being before the current layout, or a previous count limited to the same Layout Period. Elsewhere an old count is assumed to describe today's road (milestone 1's `layout_assumed`).
- **The band is too narrow at never-counted intersections.** It holds 75% of location test counts against the 80% it targets (above).
- **Uncounted hours aren't filled.** Filling the hours a count missed on its own day was left out of milestone 2 (D5 on #13).
- **Counts measure throughput.** At saturated intersections a count is capped by capacity, not by demand, and the model learns that cap.
- **Some time test rows have a very recent count.** A time test row's previous count, or its same-street neighbour's count, can be an earlier 2025 count. That's valid point-in-time, since the count came before the row's date, but it's an easier case than the typical one, where the latest count is years old. 12,432 time test rows have a previous count under 18 days old (see the results above).
- **The kept network measures fail part of #20's corridor rule.** #20 said a measure that ranks Henry's corridors low is wrong, whatever its validation score. Through-route length ranks Spadina, Avenue/University and Dupont/Dundas W low among major arterials, and distance betweenness ranks King/Roncesvalles and Avenue/University low. Henry kept both anyway (2026-12-08): the rule was there to catch measures that score well by luck, and these held their gain on the location test. Part 2's turn graph (#32), with per-direction routes and travel-time betweenness, is meant to fix these misses, and the corridor check reruns there.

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

`traffic-sim split` isn't rerun: the split is frozen in `reference/split.yaml`. Ablation configs run with `train --q50-only`. Runs are logged to the MLflow store in `data/mlflow/`. `configs/baseline.yaml` and `configs/lightgbm.yaml` pin the examples' provenance (the 2026-12-04 downloads), so `train` refuses examples built from other downloads.

Some numbers on this page come from output that isn't tracked in git (`data/` is gitignored). To regenerate each, from `python/`:

- **The through-route tables** are `scripts/through_route_check.py`'s output, saved as `data/corridors3.txt` (2026-12-06) and `data/final_corridors.txt` (2026-12-08): `uv run python scripts/through_route_check.py > ../data/final_corridors.txt`.
- **The leak audit table** is `scripts/leak_audit.py`'s output, saved as `data/final_audit3.log` (2026-12-07): the `leak_audit.py` command above, redirected to that file.
- **The repeat-count check** (12,432 time test rows with a previous count under 18 days old, and their MAE; the time test MAE without them follows from these and the whole time test's) is a query on the LightGBM predictions table that `train configs/lightgbm.yaml` writes:

  ```bash
  uv run python -c "import duckdb; print(duckdb.sql('''
      SELECT count(*) AS n, avg(abs(q50 - volume)) AS mae
      FROM '../data/lightgbm/predictions.parquet'
      WHERE test_set = 'time_test' AND years_since_last_count < 18 / 365.25'''))"
  ```

- **The pandemic recovery ratios** (matched repeat counts against 2017 to 2019, in "The pandemic period") came from a query Henry ran on the examples table on 2026-12-06. It reads only rows outside the Study Area and before 2025, so no test row. For each intersection, approach, movement and hour, the reference is the median volume over 2017 to 2019, kept where it's at least 20. For each year from 2019 and each half (H1 is January to June), it reports the median of volume divided by that reference, and how many intersections matched. Each cell rests on few intersections (18 to 158), so read the ratios as rough:

  ```bash
  uv run python -c "import duckdb; print(duckdb.sql('''
      WITH e AS (
          SELECT * FROM '../data/examples/examples.parquet'
          WHERE NOT in_study_area AND count_date < DATE '2025-01-01'
      ),
      reference AS (
          SELECT centreline_intersection_id, approach, movement, hour,
              median(volume) AS reference
          FROM e WHERE year BETWEEN 2017 AND 2019
          GROUP BY ALL HAVING median(volume) >= 20
      )
      SELECT year, CASE WHEN month <= 6 THEN 'H1' ELSE 'H2' END AS half,
          median(volume / reference) AS ratio,
          count(DISTINCT centreline_intersection_id) AS intersections
      FROM e JOIN reference USING (centreline_intersection_id, approach, movement, hour)
      WHERE year >= 2019
      GROUP BY ALL ORDER BY ALL'''))"
  ```

Contains information licensed under the Open Government Licence - Toronto.
