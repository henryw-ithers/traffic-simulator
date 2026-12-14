# ADR-0008: Project direction: a Toronto data and ML portfolio project

**Status:** Accepted (Henry, 2026-11-19)
**Date:** 2026-11-19
**Deciders:** Henry
**Supersedes:** [ADR-0001](0001-simulation-kernel-from-scratch.md), and the v0.1 scope in the README

## Context

ADRs 0001 to 0007 planned a policy-grade digital twin: a simulation kernel written from scratch in Rust, a lane-level corridor model calibrated to a standard that engineers and the public could rely on, and a design that could later be ported to other cities.

A review in November 2026 found two problems with that plan. The from-scratch kernel puts many months of physics and calibration work in front of any result, and the validation it promised depends on data that does not exist for a modern Toronto baseline (current travel times and queue observations; see [data-sources.md](../data-sources.md)).

Henry also restated what the project is for. It is a learning and portfolio project. The aim is to show real data engineering and machine-learning skills on real Toronto data, and to ship working results before chasing the full original vision.

## Decision

### 1. Purpose

The project is a portfolio and learning project about Toronto traffic. A working, reproducible result takes priority over breadth. The original vision (a public decision-support tool, multiple modes, a natural-language interface) remains an aspiration and does not drive design.

### 2. Two goals, in order

1. A Volume Model that predicts turning volumes, with uncertainty, where the City has no Turning Movement Count. It uses only data, so it ships first. Details are in [ADR-0011](0011-volume-model-and-demand.md).
2. A test of whether a Learned Controller can reduce Vehicle Delay compared with the Baseline Controller, which is the City's real signal timing reproduced in simulation. The Learned Controller starts with perfect information and moves down through Sensing Levels toward the loop detectors Toronto's signals actually have.

Vehicle Delay is the headline measure, reported as an average across the Simulation Area. Worst-approach delay, maximum queue and throughput are reported alongside it so that a controller cannot win by starving one approach.

### 3. Geography

The Study Area runs from Keele St and Parkside Dr east to the Don Valley, and from Lawrence Ave south to Lake Ontario. The data pipeline and the Volume Model cover all of it. Its edges shrink where the data is too thin for accurate results.

> Updated 2026-12-04 (Henry): the Study Area was extended west to the Humber River and north to Highway 401 west of Keele St, taking in Weston and Black Creek, so a future Simulation Area can sit there. The authoritative boundary is the data file `python/src/traffic_sim/reference/study_area.geojson`; this paragraph describes it only roughly.

The Simulation Area is a cluster of roughly 4 to 8 signals inside the Study Area. It is chosen by the data-coverage rule in [ADR-0009](0009-simulator-sumo.md) and grows outward over time. The first Simulation Area is an ordinary, data-rich cluster. Allen Rd and Eglinton Ave W comes later, as the hard case.

### 4. Toronto only

The project covers Toronto only. The portability rule from the earlier README and AGENTS.md ("would this line change for Montreal?") is dropped. Toronto-specific identifiers and schemas, such as PX numbers and Centreline IDs, may appear anywhere in the code.

### 5. Validation level

The project keeps:

- correctness checks on the simulation: determinism for a fixed seed, conservation of vehicles, physical sanity;
- calibration of the simulation against TMCs using the GEH statistic, labelled as a consistency check where TMCs also produced the demand;
- held-out test sets for the Volume Model, split by location and by time;
- a limitations section in every result write-up.

Floating-car GPS runs and video observation of queues become optional extras.

### 6. Milestones

1. Data pipeline: TMCs, Centreline, signal locations and timing for the Study Area, loaded into the project's database, with a map of TMC coverage.
2. Volume Model: baseline, then gradient boosting with quantile outputs, evaluated on held-out data. This is the first portfolio piece.
3. Simulation Area in SUMO: network, demand, Baseline Controller, and calibration against TMCs.
4. Learned Controller at perfect information, compared with the Baseline Controller. This is the second portfolio piece.
5. The Sensing Level ladder.
6. Aspirations: Allen/Eglinton as a showcase, deep-learning volume models, network-edit scenarios, an in-house simulation kernel, an interactive demo.

Each milestone ends with a short write-up in `docs/results/`: the question, the method, two or three charts, the numbers and the limitations. The README carries the headline figure from each.

## Options considered

| Option | Assessment |
|---|---|
| Keep the original plan | Most ambitious, and the in-house kernel would be impressive. Months of kernel and calibration work come before any ML, and the validation standard cannot be met with available data. |
| Data and ML only, no simulator | Fastest route to ML results. Rejected because testing AI-controlled signals is a core goal, and that needs a simulator. |
| Data and ML first, with a simulator for signal control (chosen) | The Volume Model ships in weeks on data that is plentiful. The simulator is needed only for the signal-control goal and can use an existing engine (ADR-0009). |

## Consequences

- ADR-0001 is superseded. The simulator decision moves to ADR-0009.
- The README's vision, scope and stack sections are rewritten for this direction. AGENTS.md drops the from-scratch and portability rules.
- [validation.md](../validation.md) is rewritten to the validation level above.
- Results are judged on whether they are reproducible and honest about their limits, not on whether they would support a policy decision.
- Scope discipline still applies: work outside the current milestone needs Henry's go-ahead.

## Action items

1. [x] Henry: review and accept or amend this ADR. Accepted 2026-11-19.
2. [x] Rewrite README, AGENTS.md, validation.md, data-sources.md and learning-roadmap.md to match.
3. [x] Create `docs/results/` with the write-up template when milestone 1 finishes.
