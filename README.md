# Toronto Traffic Simulator

A data engineering and machine-learning project on Toronto traffic, built on the City of Toronto's open data.

It asks two questions:

1. Can a model predict turning volumes at Toronto intersections and hours the City never counted?
2. Can a reinforcement-learning signal controller reduce delay compared with the timing Toronto actually runs?

The second question is answered in simulation. The project uses [SUMO](https://eclipse.dev/sumo/), with demand from the first question's model and a baseline built from the City's published signal timing.

## Status

| Milestone | What it produces | Status |
|---|---|---|
| 1. Data pipeline | Turning Movement Counts, Centreline, signal locations and timing for the Study Area, in DuckDB and Parquet, with a coverage map | Done: [write-up](docs/results/milestone-1-data-pipeline.md) |
| 2. Volume Model | Turning-volume predictions with uncertainty, evaluated on held-out intersections and time periods | Part 1 done: [write-up](docs/results/milestone-2-volume-model.md). Part 2a done: [write-up](docs/results/milestone-2-part-2a.md), four of seven new feature groups kept and confirmed. Part 2b (more features, band calibration) next |
| 3. Simulation Area | A calibrated SUMO model of 4 to 8 signals, using the City's real timing | Not started |
| 4. Learned Controller | An RL controller compared with the City's timing on Vehicle Delay | Not started |
| 5. Sensing Levels | How much of that improvement survives with only the sensors Toronto's signals actually have | Not started |

Each finished milestone gets a short write-up in `docs/results/` with its charts, numbers and limitations.

### Milestone 1 result

**680 of 989 Study Area signals have a TMC under their current layout and run on TransSuite.** 631 of them rely on an assumed layout: no recorded layout history, and a recent count. These numbers are for the Study Area as extended on 2026-12-04. Data downloaded 2026-12-04; method, numbers and limitations are in the [write-up](docs/results/milestone-1-data-pipeline.md), which reports the original Study Area.

![Study Area coverage map](docs/results/milestone-1-coverage-map.png)

### Milestone 2 result

**At signalized Study Area intersections it never saw, in weekday peak hours, the Volume Model's median prediction misses by 78 vehicles an hour on average, 41% of the average count there, against 153 (81%) for a historical-average baseline; 61% of its predictions are a good match by the traffic engineer's GEH < 5 test, against the baseline's 37%.** Part 1's model missed by 89 (47%), with 50% good matches. Predicting counts from 2025 onward at intersections it did see, it misses by 37 (28%) on the same slice, against the baseline's 74 (55%).

Part 2a added four groups of network and OpenStreetMap features: lanes, one-way streets, a turn graph with per-movement routes, and distances to expressway ramps and the next signal. The turn graph did most of the work. Its 10th to 90th percentile band got worse: it holds 70% of counts at never-seen intersections and 76% of later counts, against the 80% it targets (part 1: 75% and 81%); calibrating it is planned for part 2b. Both test sets were scored once, after every choice was made on validation. Method, numbers and limitations are in the [part 2a write-up](docs/results/milestone-2-part-2a.md) and, for the split, baseline and model, the [part 1 write-up](docs/results/milestone-2-volume-model.md).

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

The project covers Toronto from the Humber River east to the Don Valley, and from Lawrence Ave south to Lake Ontario. West of Keele St the north edge runs up to Highway 401, taking in Weston and Black Creek. The edges shrink where the data is too thin to support accurate predictions. Simulation starts with a small cluster of signals inside that area, chosen because every signal has a recent count under its current layout and runs on TransSuite, whose timing can be reproduced. The Allen Rd and Eglinton Ave W junction, one of the city's hardest, comes later.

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
```

An earlier version of the project, with a simulation kernel written from scratch in Rust, is kept at the git tag `archive/rust-kernel`.

## Getting started

Install [uv](https://docs.astral.sh/uv/), then:

```bash
cd python
uv sync --all-extras    # Python 3.12, dev tools, data stack and SUMO 1.28
uv run pytest           # includes a check that SUMO runs deterministically
```

The data pipeline is three commands:

```bash
uv run traffic-sim fetch    # download raw files into /data/raw/<source>/<download date>/
uv run traffic-sim build    # build /data/staged/*.parquet and /data/marts/*.parquet
uv run traffic-sim coverage # write the coverage summary, findings and map to /data/coverage/
```

`fetch` skips files already downloaded; `--force` downloads them again under today's date. It also downloads OpenStreetMap (Geofabrik's Ontario extract, about 1 GB). It also downloads Geofabrik's January 1 snapshots of Ontario from 2014 (about 8 GB), which date OSM turn restrictions and one-way tags to the year ([ADR-0016](docs/adr/0016-openstreetmap-acquisition.md), amendment 2, and [data-sources.md](docs/data-sources.md#openstreetmap)). `build` works from the raw files on disk and needs no network, apart from DuckDB downloading its spatial extension the first time. It reads the latest download of each file and the Study Area polygon in `python/src/traffic_sim/reference/study_area.geojson`. `coverage` reads the marts and writes the Study Area coverage summary, the data-quality findings and the coverage map. Each command takes `--help`. The datasets, and the OSM scripts used for milestone 3, are described in [docs/data-sources.md](docs/data-sources.md).

The Volume Model adds four:

```bash
uv run traffic-sim examples                  # one training example per count, approach, movement and hour, in /data/marts/
uv run traffic-sim split --seed 20261204     # done once; the split is frozen in reference/split.yaml
uv run traffic-sim train configs/lightgbm.yaml   # train, score the test sets into data/models/<config>/, log to data/mlflow/
uv run traffic-sim evaluate PREDICTIONS      # metrics for any predictions table
```

`split` isn't rerun; it refuses to overwrite the frozen split. The exact commands behind each milestone 2 number are under Reproducing in the [write-up](docs/results/milestone-2-volume-model.md).

## Documentation

- [GLOSSARY.md](GLOSSARY.md): the project's terms.
- [docs/adr/](docs/adr/): architecture decisions. ADR-0008 sets the current direction.
- [docs/validation.md](docs/validation.md): how results are checked.
- [docs/data-sources.md](docs/data-sources.md): datasets, licences and coverage.
- [docs/learning-roadmap.md](docs/learning-roadmap.md): background reading for each milestone.

## Possible later work

An in-house simulation kernel validated against SUMO, deep-learning volume models, comparing physical changes such as a new turning lane against better signal timing, and an interactive results map.

## Data licences

Contains information licensed under the Open Government Licence - Toronto. Map data © OpenStreetMap contributors, under the ODbL.

## License

[PolyForm Noncommercial 1.0.0](LICENSE), from 2026-12-08: free for personal, research, educational and other noncommercial use; commercial use needs written permission from Henry. Commits before this change were released under MIT, and copies made from them keep that licence.

The data sources keep their own licences (above); the licence here covers the code only.
