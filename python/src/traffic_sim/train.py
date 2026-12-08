"""``traffic-sim train CONFIG`` (issue #18): train the Volume Model a Model Config
names, score it with ``evaluate`` and log the run to MLflow.

Writes ``predictions.parquet``, ``metrics.parquet`` and, for LightGBM,
``importance.parquet`` to the output folder. The MLflow store is local:
``mlflow.db`` (SQLite) and ``artifacts/`` in the MLflow folder. Each run records
the config file's SHA-256 (tag ``config_sha256``), its parameters, the
whole-test-set metrics, and the config, split file and tables as artifacts.
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

import duckdb
import mlflow

from traffic_sim.evaluate import GEH_UNDER_5, evaluate
from traffic_sim.historical_average import historical_average
from traffic_sim.model_config import ModelConfig, load_model_config
from traffic_sim.quantile_lightgbm import quantile_lightgbm
from traffic_sim.raw import BuildError
from traffic_sim.split import load_split
from traffic_sim.staging import sql_string

__all__ = ["ModelConfig", "load_model_config", "train"]

EXPERIMENT = "volume-model"  # MLflow's word; not a GLOSSARY Experiment
METRICS = ["n", "mae", "geh_under_5_share", "band_coverage"]
Q50_ONLY_METRICS = {
    f"validation{half}_{name}"
    for half in ("", "_unseen", "_next_year")
    for name in ("n", "mae", "geh_under_5_share")
}
"""Validation overall and its two halves (``validation_halves``)."""


def validation_halves(predictions: Path, validation_ids: list[int]) -> dict:
    """Validation's n, MAE and GEH share at its unseen intersections
    (``validation_unseen_*``) and on its next-year rows elsewhere
    (``validation_next_year_*``); empty if there are no validation rows."""
    rows = duckdb.sql(f"""
        SELECT centreline_intersection_id IN ({", ".join(map(str, validation_ids))
                                               or "NULL"}) AS unseen,
            count(*), avg(abs(q50 - volume)), avg(({GEH_UNDER_5})::INTEGER)
        FROM read_parquet({sql_string(predictions)})
        WHERE test_set = 'validation' GROUP BY ALL""").fetchall()
    return {
        f"validation_{'unseen' if unseen else 'next_year'}_{name}": value
        for unseen, *values in rows
        for name, value in zip(["n", "mae", "geh_under_5_share"], values, strict=True)
    }


def train(
    config_path: Path,
    examples: Path,
    out_dir: Path,
    mlflow_dir: Path,
    q50_only: bool = False,
) -> str:
    """Train, evaluate and log the Model Config at ``config_path``.

    ``q50_only`` (LightGBM, for feature selection) scores the q50 model on the
    validation set alone and logs only ``validation_n`` and ``validation_mae``,
    with tag ``q50_only``. Returns the MLflow run ID. Raises BuildError on a bad
    config or input.
    """
    config_path, out_dir = Path(config_path), Path(out_dir)
    config = load_model_config(config_path)
    digest = hashlib.sha256(config_path.read_bytes()).hexdigest()
    if q50_only and config.model != "lightgbm":
        raise BuildError("--q50-only is for lightgbm Model Configs")
    out_dir.mkdir(parents=True, exist_ok=True)
    predictions = out_dir / "predictions.parquet"
    artifacts = [config_path, config.split, predictions]
    params: dict[str, object] = {}

    started = time.perf_counter()
    if config.model == "historical_average":
        fallbacks = historical_average(
            examples,
            config.split,
            predictions,
            name=config.name,
            exclude_pandemic_period=config.exclude_pandemic_period,
            pandemic_end=config.pandemic_end,
        )
        params |= {f"fallback_{k}": v for k, v in fallbacks.items()}
    else:
        importance, best = quantile_lightgbm(examples, config, predictions, q50_only)
        importance_file = out_dir / "importance.parquet"
        duckdb.from_df(importance).write_parquet(str(importance_file))
        artifacts.append(importance_file)
        params |= {f"best_iteration_{k}": v for k, v in best.items()}
    seconds = time.perf_counter() - started

    metrics_file = out_dir / "metrics.parquet"
    evaluate(predictions, metrics_file)
    artifacts.append(metrics_file)
    rows = duckdb.sql(f"""SELECT test_set, {", ".join(METRICS)}
        FROM read_parquet({sql_string(metrics_file)}) WHERE slice = 'all'""")
    metrics = {
        f"{test_set}_{name}": value
        for test_set, *values in rows.fetchall()
        for name, value in zip(METRICS, values, strict=True)
    }
    metrics |= validation_halves(predictions, load_split(config.split).validation_ids)

    if q50_only:
        metrics = {k: v for k, v in metrics.items() if k in Q50_ONLY_METRICS}
    params |= {
        "model": config.model,
        "seed": config.seed,
        "features": ",".join(config.features),
        "quantiles": ",".join(map(str, config.quantiles)),
        "split": config.split.name,
        "exclude_pandemic_period": config.exclude_pandemic_period,
        "pandemic_weight": config.pandemic_weight,
        "pandemic_end": config.pandemic_end.isoformat(),
        "history_mask_share": config.history_mask_share,
        **{f"hp_{k}": v for k, v in config.hyperparameters.items()},
    }
    mlflow_dir = Path(mlflow_dir).resolve()
    mlflow_dir.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(f"sqlite:///{(mlflow_dir / 'mlflow.db').as_posix()}")
    experiment = mlflow.get_experiment_by_name(EXPERIMENT)
    experiment_id = (
        experiment.experiment_id
        if experiment
        else mlflow.create_experiment(
            EXPERIMENT, artifact_location=(mlflow_dir / "artifacts").as_uri()
        )
    )
    with mlflow.start_run(experiment_id=experiment_id, run_name=config.name) as run:
        mlflow.set_tags(
            {"config_sha256": digest, "config_name": config.name}
            | ({"q50_only": "true"} if q50_only else {})
        )
        mlflow.log_params(params)
        mlflow.log_metrics(metrics | {"training_seconds": seconds})
        for path in artifacts:
            mlflow.log_artifact(str(path))
    return run.info.run_id
