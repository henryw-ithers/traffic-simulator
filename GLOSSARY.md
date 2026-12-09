# Toronto Traffic Simulator

A traffic simulation and machine-learning project for Toronto, built on the City of Toronto's open data.

## Language

### Data sources

**Toronto Open Data**:
The City of Toronto's open data portal (open.toronto.ca), the project's primary source of observations.
_Avoid_: the portal, city data, CKAN

**Centreline**:
The City of Toronto's official road network dataset, published on Toronto Open Data; the reference that City traffic datasets key their locations to.
_Avoid_: centerline, road graph (when you mean this dataset specifically)

**Turning Movement Count (TMC)**:
A City count of vehicles (and bikes and pedestrians) at one intersection, broken down by approach and movement, usually over 8 or 14 hours on a single day.
_Avoid_: traffic count, intersection count, volume (when you mean a TMC)

**PX number**:
The City of Toronto's identifier for a signalized intersection.
_Avoid_: signal ID, intersection ID

### Geography

**Study Area**:
The part of Toronto the project covers: the Humber River east to the Don Valley, Lawrence Ave south to Lake Ontario, and west of Keele St north to Highway 401 (Weston and Black Creek). The polygon is `python/src/traffic_sim/reference/study_area.geojson`. Its edges may shrink where data is too thin to support accurate results.
_Avoid_: downtown core (a smaller area), corridor (the old, narrower scope)

**Simulation Area**:
The small cluster of signalized intersections (roughly 4 to 8) inside the Study Area that is simulated and used for signal-control learning; it grows outward over time.
_Avoid_: corridor, study area (when you mean the simulated part)

**Layout Period**:
The span of time during which a location's lanes, turns and signal phasing stayed the same; a permanent layout change ends one Layout Period and starts the next.
_Avoid_: road version, geometry era

**Construction Period**:
A span of time when construction temporarily restricted or detoured traffic at a location, without by itself starting a new Layout Period.
_Avoid_: construction era, closure (unless the road was fully closed)

### Modelling

**Volume Model**:
The supervised model that predicts turning volumes, with uncertainty, for intersections, movements and times that have no Turning Movement Count.
_Avoid_: demand model (demand is what the simulator consumes, built from volumes), traffic predictor

**Confirmation Set**:
A seeded random 10% of the Volume Model's training intersections, citywide, recorded in the split file with its own seed and draw date. Its counts before the test cut-off never reach a fit, early stopping or a comparison, so a feature set chosen on validation is confirmed on it once.
_Avoid_: holdout set, second validation set, test set (the location and time test sets are separate)

### Signal control

**Baseline Controller**:
The City of Toronto's real signal timing for the Simulation Area, reproduced in the simulator (actuated where the City's signals are actuated). The timing comes from City timing sheets or field timing ([ADR-0014](docs/adr/0014-signal-timing-source.md)); a plan computed with Webster's method is a Webster plan, not the Baseline Controller.
_Avoid_: normal lights, fixed timing, current lights

**Learned Controller**:
A signal controller whose decisions come from a reinforcement-learning agent.
_Avoid_: AI lights, smart signals, RL lights

**Sensing Level**:
How much of the traffic state the Learned Controller can observe, from perfect information (every vehicle and queue) down to only the loop detectors Toronto's signals actually have.
_Avoid_: observation space (the implementation term), sensor grid

**Vehicle Delay**:
A vehicle's actual travel time through the Simulation Area minus its free-flow travel time; the project's headline congestion measure, reported as an average alongside worst-approach delay and throughput.
_Avoid_: congestion, traffic (as a measured quantity), wait time

### Reproducibility

**Model Config**:
One config that pins everything a Volume Model training result depends on: model type, features, hyperparameters, quantiles, seed, and the split it was trained and tested on ([ADR-0015](docs/adr/0015-model-configs.md)).
_Avoid_: experiment (that's a simulation config), training run, recipe

**Experiment**:
One config that pins everything a result depends on: network version, demand version, controller, Sensing Level and seed set.
_Avoid_: run, scenario (a deferred concept for network changes)
