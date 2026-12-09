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
