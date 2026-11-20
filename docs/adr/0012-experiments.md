# ADR-0012: Experiments and reproducibility

**Status:** Accepted (Henry, 2026-11-19)
**Date:** 2026-11-19
**Deciders:** Henry
**Supersedes:** [ADR-0004](0004-scenario-definition-format.md)

## Context

ADR-0004 designed a scenario format: YAML operations that edit the base network, such as adding a lane, plus separate experiment files that pin run parameters. Under [ADR-0008](0008-project-direction.md) the project's goals are the Volume Model and the Learned Controller. Neither needs network edits, but both need results that can be reproduced. The experiment-file idea from ADR-0004 still applies; the scenario vocabulary does not.

## Decision

### 1. Every result comes from an Experiment

An Experiment is one YAML file, validated by a pydantic model, that pins:

- the network version (content hash of the built SUMO network) and SUMO version;
- the demand version (Volume Model run ID and sampling settings);
- the controller (Baseline Controller, or a Learned Controller with its checkpoint);
- the Sensing Level, for Learned Controllers;
- the seed set and simulated duration.

Running an Experiment writes its results with a hash of the Experiment file, and MLflow stores the file with each run.

### 2. Results are distributions

Every simulated measure comes from the same seed set, provisionally 10 seeds, and is reported as a mean with its spread. Comparing two controllers means running both over identical seeds and demand samples.

### 3. Explicit seeds everywhere

SUMO runs with `--seed`. NumPy uses a seeded `Generator`. LightGBM and the RL library get explicit seeds. Nothing relies on unseeded global random state.

### 4. Network-edit scenarios are deferred

The scenario operation vocabulary is not built. If the project later compares physical changes, such as a new turning lane against a better signal plan, a scenario format is designed then, in its own ADR.

## Options considered

| Option | Assessment |
|---|---|
| Command-line flags and notebooks | Quick, but results cannot be traced back to their exact inputs. |
| MLflow parameters only | Covers model training well, but not the simulator inputs (network, SUMO version, seeds). |
| Experiment files, stored in MLflow (chosen) | One file says what produced a result, and MLflow keeps it next to the metrics. |

## Consequences

- ADR-0004 is superseded. Its scenario/experiment split survives in this narrower form.
- Every chart in `docs/results/` names the Experiment file that produced it.
- Network versions need a stable content hash, computed by the network build in [ADR-0009](0009-simulator-sumo.md).

## Action items

1. [x] Henry: review and accept or amend this ADR. Accepted 2026-11-19.
2. [ ] Write the Experiment pydantic model and a command that runs an Experiment.
3. [ ] Add the network content hash to the SUMO network build.
