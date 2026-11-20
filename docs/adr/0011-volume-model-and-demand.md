# ADR-0011: Volume Model and simulation demand

**Status:** Accepted (Henry, 2026-11-19)
**Date:** 2026-11-19
**Deciders:** Henry
**Supersedes:** [ADR-0005](0005-demand-representation-and-routing.md)

## Context

The City counts most intersections for 8 or 14 hours on a single day, every few years. That leaves gaps in two directions: most hours and days at a counted intersection have no count, and many intersections have no recent count at all. The simulator needs turning volumes for every junction it models, for the hours it simulates.

[ADR-0008](0008-project-direction.md) makes a Volume Model the project's first ML goal. Its predictions fill these gaps and become the simulator's demand. ADR-0005 designed an in-house trip-list format for the old kernel; SUMO has its own route files and a tool, `routeSampler`, that builds routes to match turning counts.

## Decision

### 1. What the Volume Model predicts

The model predicts turning volume for an intersection, movement (approach and turn) and time bin, with an uncertainty band. The first version uses hourly bins. The write-up for milestone 2 reports whether finer bins are worth it.

### 2. Training and evaluation data

The model trains on TMCs from the whole city, because the Study Area alone has too few counts for good accuracy. Predictions are produced and evaluated only inside the Study Area.

Test sets are held out in two ways: whole intersections the model never saw, and time periods it never saw. Both splits are fixed and recorded before any tuning. Counts taken before an intersection's current layout was built are flagged so that they do not mislead the model about today's road.

### 3. Models

1. A baseline: historical average by intersection, movement and hour, falling back to similar intersections where a location has no history.
2. LightGBM with quantile regression, predicting the median and an uncertainty band (for example the 10th and 90th percentiles).

Metrics are mean absolute error, the share of predictions with GEH under 5, and how often the true count falls inside the predicted band. scikit-learn provides splits and metrics. MLflow, run locally, tracks every training run.

Deep learning, such as graph neural networks over the road network, is an aspiration. It is worth trying only once gradient boosting clearly stops improving.

### 4. From volumes to simulation demand

At counted junctions and hours in the Simulation Area, demand uses the measured TMC. Elsewhere it uses the Volume Model. For each simulation seed, turning counts are drawn from the predicted bands, and SUMO's `routeSampler` builds vehicle routes that match them. Routes are fixed for a run.

## Options considered

| Option | Assessment |
|---|---|
| Use TMCs only, no model | No ML needed, but most simulated hours would have no data, and demand would not vary between seeds in a realistic way. |
| Origin and destination demand from the Transportation Tomorrow Survey | Gives vehicles real destinations and could model route diversion, but needs zone-level survey data and an estimation step well beyond current milestones. |
| Volume Model feeding `routeSampler` (chosen) | Uses the City's richest dataset, produces the first portfolio piece, and plugs straight into SUMO's existing tools. |

## Consequences

- ADR-0005 is superseded. Its trip-list format and demand generator are not built; SUMO route files take their place.
- Routes do not respond to congestion, so the simulation cannot show drivers diverting around a better or worse signal plan. Every write-up states this limitation.
- Calibrating the simulation against TMCs that also produced its demand is a consistency check, not validation. [validation.md](../validation.md) keeps this distinction.
- Feature data, such as road class from the Centreline and signal control mode, comes from the marts in [ADR-0010](0010-data-platform.md).

## Action items

1. [x] Henry: review and accept or amend this ADR. Accepted 2026-11-19.
2. [ ] Define and record the location and time hold-out splits.
3. [ ] Build and evaluate the baseline, then the LightGBM quantile model, with MLflow tracking.
4. [ ] Write the milestone 2 result in `docs/results/`.
5. [ ] Connect sampled volumes to `routeSampler` for the first Simulation Area.
