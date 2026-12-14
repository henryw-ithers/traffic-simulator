# ADR-0018: Optuna for the Volume Model's settings search

**Status:** Accepted (Henry, 2026-12-14)
**Date:** 2026-12-14
**Deciders:** Henry
**Builds on:** [ADR-0011](0011-volume-model-and-demand.md) (the Volume Model), [ADR-0015](0015-model-configs.md) (Model Configs), [ADR-0017](0017-volume-model-module-boundaries.md) (module boundaries)

## Context

The Volume Model's LightGBM settings (leaves per tree, learning rate, minimum rows per leaf, sampling and regularisation) are still the hand-picked values from milestone 2 part 1. Part 2b searches for better ones, after the feature batch and before conformal calibration (Henry, 2026-12-14). The search tunes the median model (q50) first, then the q10 and q90 models separately, each on its own pinball loss. Each try is a full training run of several minutes on the CPU, and runs go one at a time. So the number of tries the search needs is the main cost.

Henry chose Optuna on 2026-12-14. This ADR records that choice and how the search fits the existing code and records.

## Decision

1. **Optuna** is added as a dependency with `uv add optuna`, which records the version in `uv.lock`. It's the 5.x line (5.1.0 on PyPI on 2026-12-14), under the MIT licence.
2. **Sampler:** Optuna's default TPE sampler (Tree-structured Parzen Estimator), seeded. It uses earlier tries to choose the next one.
3. **Pruning:** a pruner stops a try early when its validation loss partway through is clearly worse than earlier tries at the same round. The pruner and its settings, such as how many rounds a try runs before it can be stopped, are set in the part 2b spec.
4. **One try at a time** (`n_jobs=1`). That matches the one-run-at-a-time CPU rule, and with a fixed seed it keeps the search repeatable.
5. **Records:**
   - Every try is logged to the existing MLflow store as a child run of the search's run, with its settings and validation loss, as training runs are now.
   - The Optuna study is stored as a SQLite file under the gitignored `data/`, so an interrupted search can resume.
   - The chosen settings are written into a Model Config ([ADR-0015](0015-model-configs.md)). The final model is trained from that Model Config like any other, so it doesn't depend on Optuna being installed.
6. **Where the code lives:** the search goes in a new module beside `quantile_lightgbm`, which it calls to fit each try ([ADR-0017](0017-volume-model-module-boundaries.md)). It reads the search ranges and trial budget from a file, not from code.
7. **Left to the spec:** the number of tries, the ranges searched, the pruning floor, and the test that checks pruning doesn't drop tries that would have won.

## Options considered

| Option | Assessment |
|---|---|
| Optuna (chosen) | A widely used, maintained, MIT-licensed library. It chooses tries from earlier results and stops losing tries early, so it needs fewer full runs. It brings in a few small packages; most of what it needs (SQLAlchemy, Alembic, PyYAML) is already installed with MLflow. |
| Hand-written random search | No new dependency and about 30 lines of code. But each try is picked blindly and nothing is stopped early, so finding settings as good takes more full runs at several minutes each. |
| Grid search | Tries every combination of a few values per setting. The number of runs multiplies with each setting added, which is too many on one CPU. |
| Hyperopt or scikit-optimize | They do similar searches, but are less actively maintained than Optuna and offer nothing it lacks here. |

## Consequences

- A new runtime dependency and its lock entries. CI installs it with `--locked` like the rest.
- A search is repeatable from its seed and settings file. Pruning decisions depend on earlier tries, so changing the try budget or the ranges changes which tries run.
- Validation intersections are used to choose the settings. The fresh Confirmation Set, checked once at the end, is what tests whether the chosen settings still help on intersections the search never saw.
- Lesson 14 (in the untracked `learning/` folder) explains the sampler, pruning and the pruning check.

## Action items

1. [x] Henry: review and accept or amend this ADR. Accepted 2026-12-14.
2. [ ] Add Optuna with `uv add optuna` when the part 2b ticket for the search starts, not before.
