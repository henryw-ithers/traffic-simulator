# ADR-0015: Model Configs for Volume Model training

**Status:** Accepted (Henry, 2026-12-04)
**Date:** 2026-12-04
**Deciders:** Henry
**Amends:** [ADR-0012](0012-experiments.md), section 1

## Context

[ADR-0012](0012-experiments.md) says every result comes from an Experiment: one validated YAML file pinning the network version, demand version, controller, Sensing Level and seeds. That fits simulation runs. Milestone 2's results come from training the Volume Model, which has none of those things. It has a model type, features, hyperparameters, a seed, the frozen split and its source data. AGENTS.md repeats ADR-0012's rule ("every result comes from an Experiment file"), so as written, a Volume Model result has no file that can produce it.

## Decision

1. A **Model Config** is one YAML file, validated by a pydantic model and stored in the repo, that pins everything a Volume Model training result depends on:
   - the model type, such as the historical-average baseline or LightGBM;
   - the features;
   - the hyperparameters;
   - the quantiles;
   - the seed;
   - the split file and the examples' source provenance.
2. `traffic-sim train CONFIG` takes a Model Config. Each run records a hash of the file, and MLflow (local file store under `data/`) stores the file with the run's metrics and predictions, as ADR-0012 does for Experiments.
3. "Experiment" keeps its meaning: a simulation config. The two terms don't overlap.
4. AGENTS.md's rule becomes: every result comes from an Experiment or a Model Config.

## Options considered

| Option | Assessment |
|---|---|
| Stretch "Experiment" to cover training runs | One word for two different things. Milestones 3 to 5 depend on Experiment meaning a simulation. |
| MLflow parameters only, no file | Breaks ADR-0012's principle that one file says what produced a result. |
| A separate term, Model Config (chosen) | Each term has one meaning, and both are reproducible the same way. |

## Consequences

- GLOSSARY.md gains "Model Config". AGENTS.md's reproducibility rule names both kinds of file.
- The baseline's `traffic-sim train baseline` (issue #17) moves to a Model Config in issue #18.

## Action items

1. [x] Henry: review and accept or amend this ADR. Accepted 2026-12-04.
2. [ ] Add the Model Config pydantic model and `train CONFIG` (issue #18).

---

## Amendment 1: optional settings for each quantile model

**Status:** Accepted (Henry, 2026-12-18)

**Context.** The Volume Model is three LightGBM models: q10, q50 and q90. Part 2b ([#40](https://github.com/henryw-ithers/traffic-simulator/issues/40)) searches settings for each one separately ([ADR-0018](0018-optuna-settings-search.md)), but a Model Config holds one set of LightGBM settings that all three share. Three search winners can't be trained as one Volume Model.

**Decision.** Section 1 gains:

- A LightGBM Model Config may have a `quantile_settings` section with an entry for any of `q10`, `q50` and `q90`. An entry can set only what the search tunes: `learning_rate`, `bagging_fraction`, `bagging_freq`, `lambda_l1` and `hyperparameters`.
- A setting in an entry replaces the shared one for that model. `hyperparameters` are replaced name by name, so an entry lists only what differs. Anything not listed comes from the shared settings.
- Each model's minimum rounds and patience are scaled by its own learning rate.
- The same checks apply to an entry as to the shared settings, after the two are combined. `historical_average` configs refuse the section.
- Everything else stays shared: the features, seed, split, provenance, target transform, sample weights, history masking, stopping rules and calibration.

```yaml
learning_rate: 0.1          # shared
hyperparameters: {num_leaves: 63, min_data_in_leaf: 50}
quantile_settings:
  q90:
    learning_rate: 0.05     # q90 only
    hyperparameters: {num_leaves: 31}   # min_data_in_leaf stays 50
```

**Options considered.**

| Option | Assessment |
|---|---|
| A section for each model in one file (chosen) | One file still says what produced a result. Existing configs don't change. |
| Three Model Configs, one per model | A result would depend on three files that must agree on features, seed and split, and something would have to check that they do. |
| The q50 winner's settings for all three models | No new code, but the q10 and q90 searches would be wasted. |

**Consequences.**

- Configs without the section train exactly as before, so earlier results still reproduce.
- MLflow logs the settings each model was trained with, not only the shared ones.
- How the q10 and q90 models' minimum improvement for early stopping is set is a separate decision, not covered here (see `min_improvement_by_quantile` in `python/src/traffic_sim/model_config.py`).

**Action items.**

1. [x] Henry: accept or amend this amendment. Accepted 2026-12-18.
2. [x] Add the section to the Model Config and training, before the settings search runs (#53).
