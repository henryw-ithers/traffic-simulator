# ADR-0010: Data platform: Toronto Open Data in DuckDB and Parquet

**Status:** Accepted (Henry, 2026-11-19)
**Date:** 2026-11-19
**Deciders:** Henry
**Supersedes:** the PostgreSQL and PostGIS storage choice in the README

## Context

[ADR-0008](0008-project-direction.md) makes this a data project as well as an ML project. The README planned PostgreSQL with PostGIS for storage, which needs a running database server for anyone who clones the repo. The three existing fetch scripts download raw files into `/data` but stop there; nothing yet cleans, joins or models them.

Toronto Open Data has most of what the project needs: TMCs going back to 1984, the Centreline, the Traffic Signals Tabular list with each signal's control mode, daily signal timing for the past seven days, and midblock speed and volume counts.

## Decision

### 1. Sources

Toronto Open Data is the primary source, and the Centreline is the reference road network that City datasets join to. Other free, openly licensed sources may be added when a specific need calls for them, and each is labelled with its licence in [data-sources.md](../data-sources.md). OpenStreetMap (lane geometry) and the Ontario Road Network (lane counts) are expected additions.

Google Maps Platform may be used only as a private sanity check, such as comparing simulated and Google travel times on a few routes. Its terms restrict storing and republishing results, so Google data is never committed, published or used for training.

### 2. Storage

DuckDB, with its spatial extension, is the query engine. Data moves through three stages, each stored as Parquet:

- raw: files exactly as downloaded, with the download date in the path;
- staged: cleaned and typed tables, one per source dataset;
- marts: joined, model-ready tables, such as TMCs matched to Centreline intersections and PX numbers.

Each stage is a Python command, so a fresh clone can rebuild everything from the raw downloads. All of `/data` stays gitignored.

### 3. Provenance

Every staged and mart table records which source datasets and download dates it came from. The signal timing archive is kept because the City only publishes the last seven days.

### 4. The Study Area is data

The Study Area boundary is a polygon in a data file in the repo, not coordinates in code. The pipeline and any later scripts read it from there.

## Options considered

| Option | Assessment |
|---|---|
| PostgreSQL with PostGIS | Standard for spatial data at scale, but needs a server to install and run, which adds setup work for the developer and for anyone trying the project. |
| pandas and Parquet with no database | Simplest setup, but spatial joins and multi-table queries get awkward without SQL. |
| DuckDB and Parquet (chosen) | SQL and spatial joins with no server; Parquet files are portable and fast; the whole pipeline runs from a clone with one command. |

Orchestration stays as plain Python commands. A tool like Dagster or Prefect can come later if the pipeline grows enough to need scheduling or a dependency graph.

## Consequences

- The README's tech stack drops PostGIS.
- The existing fetch scripts become the raw stage of the pipeline. The corridor bounding box and street lists hard-coded in them move to data files.
- Derived data built from OpenStreetMap carries ODbL share-alike obligations if published. City-only derivatives carry the Open Government Licence – Toronto attribution.
- The weekly signal timing fetch must keep running for as long as timing matters to the project.

## Action items

1. [x] Henry: review and accept or amend this ADR. Accepted 2026-11-19.
2. [ ] Add DuckDB to the project and write the staged tables for TMCs, Centreline and Traffic Signals Tabular.
3. [ ] Draw the Study Area polygon and commit it as a data file.
4. [ ] Build the first mart: TMCs joined to Centreline intersections and PX numbers inside the Study Area, plus the TMC coverage map.
