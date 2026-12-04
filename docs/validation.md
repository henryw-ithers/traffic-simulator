# Validation

**Last updated:** 2026-11-19, rewritten for [ADR-0008](adr/0008-project-direction.md)

This document says how the project checks its results. The standard is that of a portfolio project: every result is reproducible and states its limits. It does not aim to support policy decisions.

## Three kinds of checking

1. Verification asks whether the code does what it is meant to. Tests, determinism checks and sanity checks cover it.
2. Calibration tunes parameters so the model matches observations, for example SUMO's car-following parameters against Turning Movement Counts.
3. Validation tests the tuned model against observations it was not tuned on. Only validation shows that a model generalizes.

## Volume Model

The Volume Model is supervised ML, so its evaluation follows standard ML practice ([ADR-0011](adr/0011-volume-model-and-demand.md)).

- Training uses TMCs from the whole city. Evaluation uses only the Study Area.
- Two held-out test sets: intersections the model never saw in training, and time periods it never saw. Both are fixed and recorded before any tuning, and neither is used to choose models or features.
- Metrics: mean absolute error, the share of predictions with GEH under 5, and coverage of the uncertainty band (how often the true count falls inside it).
- Every model is compared with the historical-average baseline. A model that doesn't beat the baseline is not reported as an improvement.

### The split

`traffic-sim split --seed N` draws the sets once and writes them to [`python/src/traffic_sim/reference/split.yaml`](../python/src/traffic_sim/reference/split.yaml), with the seed, shares, cut-offs, date drawn and the examples' source datasets. It refuses to overwrite that file without `--force`, so git history shows the test sets were fixed before any model was trained. `label_examples` in `traffic_sim/split.py` gives each example one set, in this order:

1. Location test set: every example, in every year, at a seeded random 25% of the Study Area intersections that have at least one example.
2. Time test set: every example on or after 2025-01-01 at the other Study Area intersections.
3. Unused: examples on or after 2025-01-01 outside the Study Area. Evaluation uses only the Study Area, and training stays before the cut-off.
4. Validation set, cut from training data before 2025-01-01 so model choices never touch the test sets. It rehearses both test jobs: every example at a seeded random 10% of the remaining intersections citywide (a never-seen intersection), plus every example in 2024, the last year before the cut-off (the next year).
5. Training: everything else.

Location test rows are the `never_counted` slice in `evaluate`. The milestone 2 split was drawn on 2026-12-04 (seed 20261204) from the 2,719,128 examples of that day's build. It was redrawn the same day, with the same seed, shares and cut-offs, after the Study Area was extended west to the Humber River and north to Highway 401. No model had been tuned; the old test sets had only scored the untuned historical-average baseline. The redrawn sets:

| Set | Intersections | Counts | Examples |
|---|---:|---:|---:|
| Location test | 692 | 3,187 | 298,080 |
| Time test | 556 | 769 | 129,192 |
| Validation | 1,352 | 3,568 | 395,604 |
| Training | 4,449 | 20,689 | 1,711,452 |
| Unused | 897 | 1,100 | 184,800 |

Later the same day the layout history was extended to the new area (the Crosstown west of Keele St and the Bloor St W cycle tracks west of Keele St). The rebuild drops counts taken during construction or before the current layout there, leaving 2,704,272 examples. The split file is unchanged: sets are assigned by intersection and date, so the dropped examples simply leave their sets.

An intersection can sit in more than one of the last four sets in different years; the location test intersections are in no other set.

If a model is changed after looking at test results, the test set has been used for tuning. The write-up must say so, or the split must be redrawn.

## Simulation

### Verification gates

These must pass before calibration starts:

- Determinism: the same SUMO version, network, demand and seed give identical output. CI checks this.
- Conservation: every vehicle that enters either leaves or is still in the network at the end. SUMO's teleports (vehicles it removes when stuck) are counted and reported, and a run with many teleports is treated as broken.
- Signal programs: the Baseline Controller's phases match the City's published timing for each signal.

### Calibration against TMCs

Simulated turning flows are compared with TMCs using the GEH statistic:

GEH = √(2(m − c)² / (m + c)), where m is the modelled hourly flow and c is the counted hourly flow.

The target is GEH under 5 for at least 85% of movements, with none above 10.

The demand comes from the same TMCs (directly, or through the Volume Model trained on them), so meeting this target is a consistency check, not validation. It shows that demand generation and the simulation don't lose or invent vehicles.

### Validation (optional)

Independent observations would make the simulation results stronger, but they are optional under ADR-0008:

- floating-car GPS runs through the Simulation Area;
- queue observations at key approaches, from video or City traffic cameras;
- midblock speed counts from Toronto Open Data, as spot checks on link speeds;
- Google travel times, as a private sanity check only (see [data-sources.md](data-sources.md)).

Without them, write-ups say plainly that the simulation is calibrated, not validated.

## Comparing controllers

- The headline measure is average Vehicle Delay across the Simulation Area. Worst-approach delay, maximum queue and throughput are reported with it.
- Every comparison runs the Baseline Controller and the Learned Controller over the same seed set (provisionally 10 seeds) and the same demand samples, and reports means with spread.
- A Learned Controller is evaluated on seeds and demand samples it did not train on.

## Limitations every write-up states

- Routes are fixed for a run, so the simulation can't show drivers changing route in response to better or worse signals.
- Most TMCs are a single weekday, so day-to-day variation comes from the Volume Model's uncertainty, not from repeated observations.
- Car-following and lane changing use SUMO's built-in models with calibrated parameters.
- Whether the simulation was validated against independent data, and if so which.
