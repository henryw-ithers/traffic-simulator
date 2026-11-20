# Learning roadmap

**Last updated:** 2026-11-19, refocused for [ADR-0008](adr/0008-project-direction.md)

Background reading for each milestone, in the order the project needs it. Links carried over from the earlier roadmap were checked on 2026-07-06. Links added on 2026-11-19 point to official documentation and project pages but weren't checked one by one. Where a resource has no stable link, a search term is given instead.

Learn each topic by building the milestone that needs it. Stop reading once you could implement the thing, because the implementation teaches more than the next video.

## Milestone 1: data pipeline

### SQL and DuckDB

- [DuckDB documentation](https://duckdb.org/docs/), especially reading Parquet and CSV, and the spatial extension (`ST_` functions, spatial joins).
- If SQL is rusty: window functions and `GROUP BY` patterns matter most for count data. *Search: `Mode SQL tutorial window functions`*

### Geospatial basics

- Coordinate systems: why lat/lon (WGS84) gets projected to metres before measuring distances. *Search: `why all world maps are wrong Vox projections`*
- [GeoPandas documentation](https://geopandas.org/), for spatial joins when it's easier in Python than SQL.
- OSM tagging, from the [OSM Wiki](https://wiki.openstreetmap.org/wiki/Key:highway), alongside the project's [OSM lane audit](osm-lane-audit.md).

### Toronto's datasets

Read the data dictionaries that come with each Toronto Open Data package (TMCs, Traffic Signals Tabular, Signal Timing, Centreline). They are the authoritative description of the fields. [data-sources.md](data-sources.md) lists the packages.

## Milestone 2: Volume Model

- Gradient boosting: [LightGBM documentation](https://lightgbm.readthedocs.io/), including the `quantile` objective. *Search: `StatQuest gradient boost`* for intuition first.
- Quantile regression and prediction intervals: what a 10th to 90th percentile band means, and how to check its coverage. *Search: `quantile regression prediction intervals explained`*
- Evaluation without leakage: grouped splits by location (scikit-learn's `GroupKFold`) and time-based splits. *Search: `scikit-learn cross-validation group time series split`*
- [MLflow documentation](https://mlflow.org/docs/latest/), for local experiment tracking.
- The GEH statistic, which is defined in [validation.md](validation.md).

## Milestone 3: Simulation Area

### Traffic flow fundamentals

- [Shockwave traffic jam experiment (Sugiyama et al., Nagoya)](https://www.youtube.com/watch?v=DMK4Xp7g5gI). Three minutes. Cars on a ring road form a jam with no obstruction; the jam emerges from car-following behaviour.
- [CVEN9422 (UNSW): Traffic flow theory, part 1](https://www.youtube.com/watch?v=nzeHzzqFIYk). Fundamental diagram and time-space diagrams.
- [NPTEL: Traffic Engineering & Management (IIT Bombay)](https://nptel.ac.in/courses/105101008). The full course; the early lectures and [microscopic modelling](https://www.youtube.com/watch?v=4k-yIrPu5hA) are the relevant parts.
- [traffic-simulation.de](https://traffic-simulation.de/): Martin Treiber's browser simulations of the IDM car-following model, with live parameter sliders. Good for intuition about the parameters you'll calibrate in SUMO.
- Treiber and Kesting, *Traffic Flow Dynamics*: the reference book for car-following models.

### SUMO

- [SUMO documentation](https://sumo.dlr.de/docs/). Read these first: [netconvert](https://sumo.dlr.de/docs/netconvert.html) (building networks from OSM), [Traffic Lights](https://sumo.dlr.de/docs/Simulation/Traffic_Lights.html) (fixed and actuated programs), [TraCI](https://sumo.dlr.de/docs/TraCI.html) (controlling SUMO from Python), and the routeSampler tool (fitting routes to counts; *search: `SUMO routeSampler turn counts`*).
- SUMO's [vehicle type and car-following documentation](https://sumo.dlr.de/docs/Definition_of_Vehicles,_Vehicle_Types,_and_Routes.html) explains the available models and their parameters.
- [TorontoSUMONetworks](https://github.com/Jahandad-Baloch/TorontoSUMONetworks): an existing Toronto network build to read before writing ours.

### Signal control

- Practical Engineering, "How Do Traffic Signals Work?": detector loops, controllers and actuated logic. [Written version](https://practical.engineering/blog/2019/5/11/how-do-traffic-signals-work).
- Road Guy Rob, a working traffic engineer's channel. *Search: `Road Guy Rob traffic signals green light`*
- The FHWA Signal Timing Manual, for cycle, split, offset, ring-barrier structure and gap-out versus max-out. *Search: `FHWA Signal Timing Manual PDF`*

### Calibration

- The FHWA Traffic Analysis Toolbox Volume III, a practitioner's guide to calibrating microsimulation. *Search: `FHWA Traffic Analysis Toolbox Volume III`*

## Milestones 4 and 5: Learned Controller and Sensing Levels

- David Silver's reinforcement learning course (DeepMind/UCL) for the foundations: MDPs, value functions, policy gradients. *Search: `David Silver reinforcement learning course`*
- [OpenAI Spinning Up](https://spinningup.openai.com/), for practical deep RL, especially PPO and DQN.
- [Gymnasium documentation](https://gymnasium.farama.org/), for the environment interface.
- [sumo-rl](https://github.com/LucasAlegre/sumo-rl): the README and examples, including how it defines observations and rewards. Its default observation is the starting point for the perfect-information Sensing Level.
- [Stable-Baselines3 documentation](https://stable-baselines3.readthedocs.io/), for tested implementations of standard algorithms.
- Partial observability, for the Sensing Level ladder. *Search: `POMDP explained reinforcement learning`*

## Later

Deep learning on road networks (graph neural networks), building a simulation kernel, and interactive maps are on the aspirations list in ADR-0008. Don't study them until a milestone needs them.
