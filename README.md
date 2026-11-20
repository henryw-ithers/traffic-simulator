# Toronto Traffic Simulator

A data engineering and machine-learning project on Toronto traffic, built on the City of Toronto's open data.

It asks two questions:

1. Can a model predict turning volumes at Toronto intersections and hours the City never counted?
2. Can a reinforcement-learning signal controller reduce delay compared with the timing Toronto actually runs?

The second question is answered in simulation. The project uses [SUMO](https://eclipse.dev/sumo/), with demand from the first question's model and a baseline built from the City's published signal timing.

## Status

| Milestone | What it produces | Status |
|---|---|---|
| 1. Data pipeline | Turning Movement Counts, Centreline, signal locations and timing for the Study Area, in DuckDB and Parquet, with a coverage map | In progress |
| 2. Volume Model | Turning-volume predictions with uncertainty, evaluated on held-out intersections and time periods | Not started |
| 3. Simulation Area | A calibrated SUMO model of 4 to 8 signals, using the City's real timing | Not started |
| 4. Learned Controller | An RL controller compared with the City's timing on Vehicle Delay | Not started |
| 5. Sensing Levels | How much of that improvement survives with only the sensors Toronto's signals actually have | Not started |

Each finished milestone gets a short write-up in `docs/results/` with its charts, numbers and limitations.

## How it works

```
Toronto Open Data (TMCs, Centreline, signals, timing) + OpenStreetMap
        │
        ▼
Data pipeline: raw → staged → marts   (DuckDB, Parquet)
        │
        ├──► Volume Model (LightGBM quantile regression, tracked in MLflow)
        │           │
        │           ▼
        │    Sampled turning counts → SUMO routeSampler → vehicle routes
        │                                                     │
        ▼                                                     ▼
SUMO network (netconvert from OSM, linked to Centreline IDs and PX numbers)
        │
        ▼
Simulation Area runs: Baseline Controller vs Learned Controller (sumo-rl)
        │
        ▼
Experiments → Vehicle Delay, worst-approach delay, throughput, over 10 seeds
```

## Study Area

The project covers Toronto from Keele St and Parkside Dr east to the Don Valley, and from Lawrence Ave south to Lake Ontario. The edges shrink where the data is too thin to support accurate predictions. Simulation starts with a small cluster of signals inside that area, chosen because every signal has a recent count and published timing. The Allen Rd and Eglinton Ave W junction, one of the city's hardest, comes later.

## Stack

| Area | Choice |
|---|---|
| Language | Python 3.12+ |
| Data | DuckDB with the spatial extension, Parquet |
| ML | scikit-learn, LightGBM, MLflow |
| Simulation | SUMO via `libsumo` and TraCI |
| Reinforcement learning | `sumo-rl` (Gymnasium) |
| Configs | YAML validated with pydantic |

The reasoning behind each choice is in the [ADRs](docs/adr/).

## Repository layout

```
/python     traffic_sim package: pipeline, models, simulation, experiments
/data       gitignored: raw downloads and derived Parquet files
/docs       ADRs, validation method, data sources, result write-ups
/core       Rust kernel from the project's earlier direction, being removed
```

## Getting started

There's nothing to run end to end yet. The Python package and its tests install with:

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e "python[dev,data]"
pytest python/tests
```

The data fetch scripts are described in [docs/data-sources.md](docs/data-sources.md). The setup moves to `uv`, with SUMO installed from PyPI, as part of [ADR-0009](docs/adr/0009-simulator-sumo.md).

## Documentation

- [GLOSSARY.md](GLOSSARY.md): the project's terms.
- [docs/adr/](docs/adr/): architecture decisions. ADR-0008 sets the current direction.
- [docs/validation.md](docs/validation.md): how results are checked.
- [docs/data-sources.md](docs/data-sources.md): datasets, licences and coverage.
- [docs/learning-roadmap.md](docs/learning-roadmap.md): background reading for each milestone.

## Possible later work

An in-house simulation kernel validated against SUMO, deep-learning volume models, comparing physical changes such as a new turning lane against better signal timing, and an interactive results map.

## Data licences

Contains information licensed under the Open Government Licence – Toronto. Map data © OpenStreetMap contributors, under the ODbL.

## License

[MIT](LICENSE)
