# AGENTS.md

Guidance for AI coding agents and contributors working in this repository.

## Project status

The project was redirected in November 2026 ([ADR-0008](docs/adr/0008-project-direction.md)). It is now a Toronto data and machine-learning portfolio project that uses SUMO as its simulator ([ADR-0009](docs/adr/0009-simulator-sumo.md)). ADRs 0001 to 0007 are superseded and kept for history only; don't follow them.

The earlier Rust kernel was removed from main; it's kept at the git tag `archive/rust-kernel`. The current milestone is milestone 2 part 2, more Volume Model features (spec #25). Milestone 2 part 1, the Volume Model (spec #13), and milestone 1, the data pipeline, are done.

## Scope discipline

Work toward the current milestone in ADR-0008. Its list of milestones runs: data pipeline, Volume Model, SUMO Simulation Area, Learned Controller, Sensing Levels, then aspirations.

- Don't start later-milestone work unless Henry asks for it.
- Don't add abstractions, options or generality "for later". The aspirations list is not a design target.

## Vocabulary

Read [GLOSSARY.md](GLOSSARY.md) before naming anything. Use its terms in code, tests, issues and docs (Study Area, Simulation Area, Volume Model, Baseline Controller, Learned Controller, Sensing Level, Vehicle Delay, Experiment, Model Config), and avoid the synonyms it lists.

## Architecture

- `/python`: the `traffic_sim` package. Data pipeline, Volume Model, SUMO network and demand builds, controllers, experiments and evaluation.
- SUMO, installed from PyPI and driven through `libsumo` or TraCI. Use it unmodified; don't reimplement simulation physics.
- `/data`: gitignored. Raw downloads and derived Parquet files. Never commit data.
- `/docs`: ADRs, validation methodology, data sources and licensing, result write-ups in `docs/results/`.

## Conventions

- Python: format and lint with `ruff` and `black`, and type-hint public functions. Use `pydantic` or `dataclasses` for configs, not loose dicts.
- Data: DuckDB and Parquet, in the raw, staged and marts stages from [ADR-0010](docs/adr/0010-data-platform.md). Every derived table records its source datasets and download dates.
- Reproducibility: every result comes from an Experiment file ([ADR-0012](docs/adr/0012-experiments.md)) or, for Volume Model training, a Model Config ([ADR-0015](docs/adr/0015-model-configs.md)). All randomness takes an explicit seed, including SUMO's `--seed`, NumPy `Generator`s, LightGBM and RL libraries.
- Signal control: the Baseline Controller and Learned Controllers must be interchangeable behind one interface, so an Experiment can swap them without other code changes.
- Toronto-specific identifiers and schemas (PX numbers, Centreline IDs, City dataset fields) are fine anywhere. The project covers Toronto only.
- Study Area and Simulation Area boundaries live in data files, not in code.
- Don't commit datasets, credentials or `.env` files. Google Maps data is never stored in the repo or used for training (see [data-sources.md](docs/data-sources.md)).

## Architecture decisions require Henry's sign-off

Henry decides every architecture question: language and framework, storage, external dependencies, data formats and module boundaries.

- Don't pick or change an architectural approach on your own and present it as settled. Propose options with trade-offs and get agreement first.
- Record non-trivial decisions as ADRs in `docs/adr/`, numbered sequentially, in the format of ADR-0008 onward, with Henry under **Deciders**. Agents write them as Proposed; only Henry accepts them. See [docs/agents/domain.md](docs/agents/domain.md).
- If a task implies an architectural choice that no accepted ADR covers, stop and ask.

## Commands

From `python/`, using [uv](https://docs.astral.sh/uv/). It installs Python 3.12 from `.python-version` and SUMO from PyPI:

```bash
uv sync --all-extras    # dev tools, data stack, SUMO (pinned in pyproject.toml)
uv run pytest           # tests incl. the SUMO determinism check
uv run ruff check .
uv run black --check .
```

Add dependencies with `uv add` so `uv.lock` stays current; CI installs with `--locked`. Changing the SUMO version is a deliberate change (ADR-0009). CI (`.github/workflows/ci.yml`) runs the above on Ubuntu and Windows.

The data pipeline (needs network for `fetch`; CI doesn't run it):

```bash
uv run traffic-sim fetch      # raw Toronto Open Data, OSM (Geofabrik, ohsome) and TTC GTFS into /data/raw/
uv run traffic-sim build      # staged and mart Parquet tables
uv run traffic-sim coverage   # Study Area coverage summary, data-quality findings, map
uv run traffic-sim examples    # Volume Model examples: label, features, rows dropped per filter
uv run traffic-sim split --seed N  # the frozen test sets; refuses to overwrite without --force
uv run traffic-sim evaluate PREDICTIONS  # MAE, GEH share, band coverage by test set and slice
```

## Agent skills

### Issue tracker

Issues and specs live in GitHub Issues for `henryw-ithers/traffic-simulator`, via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: root `GLOSSARY.md` plus `docs/adr/`. See `docs/agents/domain.md`.
