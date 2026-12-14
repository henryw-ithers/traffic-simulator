# ADR-0017: Module boundaries for the Volume Model's code

**Status:** Accepted (Henry, 2026-12-14)
**Date:** 2026-12-13
**Deciders:** Henry
**Builds on:** [ADR-0011](0011-volume-model-and-demand.md) (the Volume Model), [ADR-0015](0015-model-configs.md) (Model Configs)

## Context

Milestone 2 part 2a ([#25](https://github.com/henryw-ithers/traffic-simulator/issues/25), tickets #26 to #37 and #39) grew three files that each had several reasons to change:

- `quantile_lightgbm.py` fitted the models, saved them, predicted from saved models and computed permutation importance. Training and `predict` each had their own copy of the row preparation (the `refit_` neighbour swap, history blanking at location test intersections, number and category coding), so a change to one could silently leave the other reading rows differently.
- `examples.py` built every feature group (calendar, lanes, one-way legs, turn restrictions, the turn graph, neighbours, the area trend, access spacing and the rest) inside one 760-line function and one SQL query.
- The compass logic (which side a bearing is on, which leg is taken for a side, which side a movement leaves on) was written out in five places, in Python and in SQL, including two hand-written `"NESW".index` sums in `turn_graph.py`.

Part 2b adds conformal calibration of the band, an Optuna hyperparameter search and another feature batch. Each of those lands in one of these files. Henry approved the refactor on 2026-12-13; this ADR records the boundaries it drew.

## Decision

Each module has one reason to change. Behaviour doesn't change: the refactor was checked by rebuilding the examples and rerunning `predict` before and after, with identical output.

1. **The LightGBM Volume Model** is three modules:
   - `quantile_lightgbm`: fitting, early stopping, and the row preparation shared by training and prediction (`labelled_examples`, `feature_matrix`, `blank_history`, `volume_from`). Changes when the way models are fitted changes (calibration, a search).
   - `saved_model`: `save_models`, `load_saved_config` and `predict`. Changes when the saved model's format or the predict command changes. It prepares rows with `quantile_lightgbm`'s functions, so it can't drift from training.
   - `importance`: `mae_importance`. Changes when the importance method changes.
2. **The examples** are a package, `traffic_sim.examples`, with one module per feature group: `road_class`, `calendar`, `history`, `street_neighbours`, `transit`, `through_routes`, `area_trend`, `lanes`, `one_way`, `turn_restrictions`, `turn_graph` and `access_spacing`. Each registers its relations on the DuckDB connection and gives its CTEs. The package's `examples()` applies the filters, reads the split, and joins every group's piece in one query; the examples' column list stays in that one place, in its documented order. A new feature group is a new module plus its columns and join. Every name other code imported from the old `traffic_sim.examples` module still imports from the package.
3. **`compass`** holds the compass sides: `side`, `off_axis`, `leg_per_side`, `exit_side` and its inverse `turn_steps`, and the SQL forms `side_sql` and `exit_side_sql`, generated from the same `SIDES` and `TURN_STEPS`. Every other module asks it rather than doing its own arithmetic.

## Options considered

| Option | Assessment |
|---|---|
| Keep the three files | No work now, but part 2b's three changes would each land in a file that already does several jobs, and predict could keep drifting from training. |
| Split by feature group, one query (chosen) | Each group is read and changed alone; one query keeps DuckDB's plan, and so the output, the same as before. |
| Split by feature group, one temp table per group joined at the end | Groups would be fully separate, but it changes how DuckDB runs the build and could change ties in the window functions, so the before-and-after check couldn't prove nothing changed. Can be revisited. |

## Consequences

- Imports move: `predict` and `save_models` come from `traffic_sim.saved_model`, `mae_importance` from `traffic_sim.importance`, and `side` and the leg-per-side choice from `traffic_sim.compass` (`network_features._leg_per_side` is now `compass.leg_per_side`).
- The Python `side` rounds half to even and `side_sql` rounds half away from zero, so a bearing of exactly 45, 135, 225 or 315 degrees can land on different sides in Python and SQL. The refactor keeps both as built and documents it in `compass`.
- The examples package's group modules read their own reference files (lane defaults, school calendar and closures). Only `CONTINUATIONS_FILE` and `RUSH_HOUR_FILE`, which tests point at fixtures, are still looked up on the package at call time.

## Action items

1. [x] Henry: review and accept or amend this ADR. Accepted 2026-12-14.
