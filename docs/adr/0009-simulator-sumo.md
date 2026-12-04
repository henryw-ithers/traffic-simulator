# ADR-0009: Simulator: SUMO, driven from Python

**Status:** Accepted (Henry, 2026-11-19)
**Date:** 2026-11-19
**Deciders:** Henry
**Supersedes:** [ADR-0002](0002-core-simulation-data-model.md), [ADR-0003](0003-kernel-python-interface.md), [ADR-0006](0006-scaffolding-choices.md), [ADR-0007](0007-network-file-format.md); the simulator half of [ADR-0001](0001-simulation-kernel-from-scratch.md)

## Context

[ADR-0008](0008-project-direction.md) makes signal control the project's simulation goal and puts working results ahead of building infrastructure. The repo holds a stub Rust kernel with PyO3 bindings, and four ADRs that design a lane-level ECS kernel and its network file format. None of the physics exists yet: car-following, lane changes, actuated signals and calibration would all have to be written and validated in-house before any signal-control work could start.

SUMO is an open-source microscopic traffic simulator (EPL-2.0) with built-in car-following models, actuated signal control, a network builder that reads OpenStreetMap, and tools that fit vehicle routes to observed counts. Python can step it, read its state and change its signals while it runs. The RL library `sumo-rl` wraps it as a Gymnasium environment.

## Decision

### 1. SUMO is the simulator, used unmodified

The project runs SUMO as published and controls it from Python: `libsumo` (in-process) for training and batch runs, and TraCI for debugging. SUMO and its Python packages are installed from PyPI (`eclipse-sumo`, `libsumo`, `traci`) at a pinned version, so a fresh clone needs no separate installer. The project does not change SUMO's source.

Car-following uses SUMO's built-in models (Krauss by default; IDM and EIDM are available). Calibration tunes their parameters.

### 2. Network built with netconvert from OSM and the Centreline

SUMO's `netconvert` builds the network from OpenStreetMap, which has lane counts and, on about a third of arterials, turn lanes. The Centreline does not hold lane data, so it supplies City identifiers rather than geometry.

A crosswalk table maps SUMO junction and edge IDs to Centreline IDs and PX numbers. TMCs, signal timing and Volume Model outputs join to the simulation through this table.

Junctions in the Simulation Area are checked by hand against aerial imagery. Corrections are stored as SUMO plain-XML patch files that the build applies, so the network can be rebuilt from its inputs. The [TorontoSUMONetworks](https://github.com/Jahandad-Baloch/TorontoSUMONetworks) toolkit (MIT) is a reference for this pipeline.

### 3. Baseline Controller from City timing

> Amended by [ADR-0014](0014-signal-timing-source.md): the timing dataset turned out to be frozen and unusable. Timing now comes from City timing sheets and field timing, with Webster plans in the meantime.

The City's Traffic Signal Timing data, archived weekly by the fetch script, is converted to SUMO signal programs. Signals that the Traffic Signals Tabular dataset lists as actuated get SUMO's actuated control, and fixed-time signals get fixed programs.

### 4. Choosing the Simulation Area

> Amended by [ADR-0014](0014-signal-timing-source.md): the timing-dataset condition is replaced by `SIGNALSYSTEM = TransSuite`, and counts flagged `layout_assumed` also qualify.

Every signal in a Simulation Area must have:

- a TMC taken after the junction's current lane layout was built, so construction-era counts do not qualify;
- timing in the City's timing dataset, which excludes SCOOT and SCATS adaptive signals;
- a layout that OSM represents correctly, after hand-checking.

The first Simulation Area also needs ordinary geometry. Allen Rd and Eglinton Ave W, with expressway ramps, a split junction and an LRT station, comes later.

### 5. Retiring the Rust kernel

The current commit is tagged `archive/rust-kernel`. `core/` and the PyO3 bindings are then removed from main, and CI becomes Python-only. The Python environment is managed with `uv` and a committed lockfile.

## Options considered

| Option | Assessment |
|---|---|
| In-house Rust kernel (ADRs 0001 to 0007) | Full ownership of the model and strong engineering to show. AI tools speed up writing the code, but making it behave like real traffic and calibrating it would still take months before any signal-control result. |
| SUMO (chosen) | Mature physics, actuated signals, OSM import, count-based route fitting and a maintained RL wrapper. New car-following models would need C++ changes to SUMO, which this project does not need. |
| CityFlow | Fast and built for RL, but development stopped around 2021 and it has no actuated signal control, which the Baseline Controller needs. |

## Consequences

- ADRs 0002, 0003, 0006 and 0007 are superseded. Their network format, ECS model and kernel boundary no longer apply. `docs/formats/network-format.md` is deleted; it remains in the archive tag.
- The project's own engineering moves to the network build, the crosswalk, timing conversion, calibration and the RL environment.
- Determinism now depends on SUMO: the same SUMO version, network, demand and seed should give identical output. A CI test runs a short simulation twice and compares the outputs.
- The pinned SUMO version is part of every Experiment ([ADR-0012](0012-experiments.md)). Upgrading SUMO is a deliberate change.
- An in-house kernel remains an aspiration: it could later sit behind the same Python interface and be validated against SUMO.
- [osm-lane-audit.md](../osm-lane-audit.md) stays valid, because OSM is still the lane source.

## Action items

1. [x] Henry: review and accept or amend this ADR. Accepted 2026-11-19.
2. [x] Tag `archive/rust-kernel`, remove `core/`, and switch CI and packaging to `uv` with Python-only jobs plus the SUMO determinism check. Done 2026-11-19 (SUMO 1.28.0).
3. [ ] Build the network for a candidate Simulation Area with netconvert and produce the crosswalk table.
4. [ ] Convert City timing for those signals into SUMO programs and check them against the published phasing.
5. [ ] Apply the selection rule to candidate clusters and record the chosen first Simulation Area.
