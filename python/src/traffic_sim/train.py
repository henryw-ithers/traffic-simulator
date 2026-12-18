"""``traffic-sim train CONFIG`` (issue #18): train the Volume Model a Model Config
names, score it with ``evaluate`` and log the run to MLflow.

Writes ``predictions.parquet``, ``metrics.parquet`` and, for LightGBM,
``importance.parquet`` and ``validation_curve.parquet`` (the q50 model's
validation loss per round, issue #39) to the output folder, each with the
examples' source datasets and download dates in a ``provenance`` column. The
MLflow store is local: ``mlflow.db`` (SQLite) and ``artifacts/`` in the MLflow
folder. Each run records the config file's SHA-256 (tag ``config_sha256``),
its parameters, the whole-test-set metrics, the examples' provenance
(parameter ``provenance``), and the config, split file and tables as
artifacts. If the Model Config pins a provenance, examples from any other
sources are refused.

A full LightGBM run (not ``q50_only``) also saves the refit models that
predicted the test sets in ``model/`` under the output folder and as MLflow
artifacts under ``model/`` (``saved_model.save_models``); ``traffic-sim
predict`` reads them (issue #37).
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

import duckdb
import mlflow

from traffic_sim.evaluate import GEH_UNDER_5, evaluate
from traffic_sim.historical_average import historical_average
from traffic_sim.model_config import load_model_config
from traffic_sim.quantile_lightgbm import quantile_lightgbm
from traffic_sim.raw import BuildError
from traffic_sim.saved_model import save_models
from traffic_sim.split import (
    CONFIRMATION,
    VALIDATION,
    examples_provenance,
    examples_provenance_sql,
    id_list,
    load_split,
    provenance_text,
    require_examples,
)
from traffic_sim.staging import sql_string

MODEL_DIR = "model"  # a full LightGBM run's saved refit models (issue #37)
EXPERIMENT = "volume-model"  # MLflow's word; not a GLOSSARY Experiment
METRICS = ["n", "mae", "geh_under_5_share", "band_coverage"]
Q50_ONLY_METRICS = {
    f"validation{half}_{name}"
    for half in ("", "_unseen", "_next_year")
    for name in ("n", "mae", "geh_under_5_share")
}
"""Validation overall and its two halves (``validation_halves``)."""
CONFIRM_METRICS = {
    f"{CONFIRMATION}_{name}" for name in ("n", "mae", "geh_under_5_share")
}
"""The Confirmation Set's, logged with ``confirm`` (issue #36)."""


def use_mlflow(mlflow_dir: Path) -> str:
    """Point MLflow at the local store in ``mlflow_dir`` (``mlflow.db`` and
    ``artifacts/``) and return the ID of its ``EXPERIMENT``, created if new."""
    mlflow_dir = Path(mlflow_dir).resolve()
    mlflow_dir.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(f"sqlite:///{(mlflow_dir / 'mlflow.db').as_posix()}")
    experiment = mlflow.get_experiment_by_name(EXPERIMENT)
    if experiment:
        return experiment.experiment_id
    return mlflow.create_experiment(
        EXPERIMENT, artifact_location=(mlflow_dir / "artifacts").as_uri()
    )


def validation_halves(predictions: Path, validation_ids: list[int]) -> dict:
    """Validation's n, MAE and GEH share at its unseen intersections
    (``validation_unseen_*``) and on its next-year rows elsewhere
    (``validation_next_year_*``); empty if there are no validation rows."""
    rows = duckdb.sql(f"""
        SELECT centreline_intersection_id IN ({id_list(validation_ids)}) AS unseen,
            count(*), avg(abs(q50 - volume)), avg(({GEH_UNDER_5})::INTEGER)
        FROM read_parquet({sql_string(predictions)})
        WHERE test_set = '{VALIDATION}' GROUP BY ALL""").fetchall()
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
    confirm: bool = False,
) -> str:
    """Train, evaluate and log the Model Config at ``config_path``.

    ``q50_only`` (LightGBM, for feature selection) scores the q50 model on the
    validation set alone and logs only validation's metrics
    (``Q50_ONLY_METRICS``): its n, MAE and GEH share, overall and in its two
    halves (``validation_halves``), with tag ``q50_only``. ``confirm`` (with
    ``q50_only``, issue #36) also scores that q50 model on the Confirmation
    Set, logging ``confirmation_n``, ``confirmation_mae`` and
    ``confirmation_geh_under_5_share`` with tag ``confirm``. ``confirm``
    without ``q50_only`` (issue #50) is the confirm step for the band:
    selection's three models score validation and the Confirmation Set, with
    the calibrated band if the Model Config has ``calibrate_band``, and no
    test set is predicted nor model saved. Every run logs each set's band
    coverage per calibration group (``<set>_band_coverage_counted_before``,
    ``..._never_counted``; not with ``q50_only``) and a calibrated run its
    widenings (parameters ``widening_counted_before``,
    ``widening_never_counted``). Returns the
    MLflow run ID. Raises BuildError on a bad config or input.
    """
    config_path, out_dir = Path(config_path), Path(out_dir)
    config = load_model_config(config_path)
    digest = hashlib.sha256(config_path.read_bytes()).hexdigest()
    if q50_only and config.model != "lightgbm":
        raise BuildError("--q50-only is for lightgbm Model Configs")
    require_examples(examples)
    provenance = provenance_text(examples_provenance(examples))
    if config.provenance is not None and (
        provenance_text(config.provenance) != provenance
    ):
        raise BuildError(
            f"{config_path} pins provenance {provenance_text(config.provenance)!r}"
            f" but the examples at {examples} have {provenance!r}"
        )
    con = duckdb.connect()

    def write_with_provenance(relation: str, out: Path) -> None:
        con.execute(f"""COPY (SELECT *, {examples_provenance_sql(examples)}
            AS provenance FROM {relation}) TO {sql_string(out)} (FORMAT parquet)""")

    out_dir.mkdir(parents=True, exist_ok=True)
    predictions = out_dir / "predictions.parquet"
    artifacts = [config_path, config.split, predictions]
    params: dict[str, object] = {}
    model_dir: Path | None = None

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
        fitted = quantile_lightgbm(
            examples,
            config,
            predictions,
            only="q50" if q50_only else None,
            confirm=confirm,
        )
        importance_file = out_dir / "importance.parquet"
        con.register("importance", fitted.importance)
        write_with_provenance("importance", importance_file)
        curve_file = out_dir / "validation_curve.parquet"
        con.register("curve", fitted.curve)
        write_with_provenance("curve", curve_file)
        artifacts += [importance_file, curve_file]
        params |= {f"best_iteration_{k}": v for k, v in fitted.best_iteration.items()}
        params |= {f"rounds_trained_{k}": v for k, v in fitted.rounds_trained.items()}
        params["early_stopping_min_delta"] = fitted.min_delta["q50"]
        params |= {
            f"early_stopping_min_delta_{k}": v for k, v in fitted.min_delta.items()
        }
        if fitted.widenings is not None:
            params |= {
                f"widening_{group}": value
                for group, value in fitted.widenings.model_dump().items()
            }
        if fitted.refit_models:
            model_dir = out_dir / MODEL_DIR
            save_models(
                fitted.refit_models,
                config_path,
                config.split,
                model_dir,
                fitted.widenings,
            )
    seconds = time.perf_counter() - started

    metrics_file = out_dir / "metrics.parquet"
    evaluate(predictions, metrics_file)
    con.execute(f"""CREATE TABLE metrics AS
        SELECT * FROM read_parquet({sql_string(metrics_file)})""")
    write_with_provenance("metrics", metrics_file)
    artifacts.append(metrics_file)
    rows = duckdb.sql(f"""SELECT test_set, {", ".join(METRICS)}
        FROM read_parquet({sql_string(metrics_file)}) WHERE slice = 'all'""")
    metrics = {
        f"{test_set}_{name}": value
        for test_set, *values in rows.fetchall()
        for name, value in zip(METRICS, values, strict=True)
    }
    groups = duckdb.sql(f"""SELECT test_set, replace(slice_value, ' ', '_'),
            band_coverage
        FROM read_parquet({sql_string(metrics_file)})
        WHERE slice = 'calibration_group'""")
    metrics |= {
        f"{test_set}_band_coverage_{group}": value
        for test_set, group, value in groups.fetchall()
    }
    metrics |= validation_halves(predictions, load_split(config.split).validation_ids)

    if q50_only:
        kept = Q50_ONLY_METRICS | (CONFIRM_METRICS if confirm else set())
        metrics = {k: v for k, v in metrics.items() if k in kept}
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
        "provenance": provenance,
        **{f"hp_{k}": v for k, v in config.hyperparameters.items()},
        **{f"hp_{k}": v for k, v in config.typed_parameters.items()},
    }
    if config.model == "lightgbm":  # logged as before they were typed fields
        params |= {
            "hp_num_boost_round": config.num_boost_round,
            "hp_early_stopping_rounds": config.early_stopping_rounds,
            "hp_early_stopping_min_rounds": config.early_stopping_min_rounds,
            "hp_early_stopping_min_improvement": (
                config.early_stopping_min_improvement
            ),
            "hp_min_improvement_by_quantile": config.min_improvement_by_quantile,
            "hp_target_transform": config.target_transform,
            "calibrate_band": config.calibrate_band,
            # as scaled to the learning rate (issue #49)
            "early_stopping_rounds_used": config.scaled_early_stopping_rounds,
            "early_stopping_min_rounds_used": config.scaled_early_stopping_min_rounds,
        }
    if config.quantile_settings is not None:  # what each model trained with
        for name in fitted.best_iteration:
            own = config.for_quantile(name)
            params |= {
                f"hp_{k}_{name}": v
                for k, v in (own.hyperparameters | own.typed_parameters).items()
            } | {
                f"early_stopping_rounds_used_{name}": own.scaled_early_stopping_rounds,
                f"early_stopping_min_rounds_used_{name}": (
                    own.scaled_early_stopping_min_rounds
                ),
            }
    with mlflow.start_run(
        experiment_id=use_mlflow(mlflow_dir), run_name=config.name
    ) as run:
        mlflow.set_tags(
            {"config_sha256": digest, "config_name": config.name}
            | ({"q50_only": "true"} if q50_only else {})
            | ({"confirm": "true"} if confirm else {})
        )
        mlflow.log_params(params)
        mlflow.log_metrics(metrics | {"training_seconds": seconds})
        for path in artifacts:
            mlflow.log_artifact(str(path))
        if model_dir is not None:
            mlflow.log_artifacts(str(model_dir), MODEL_DIR)
    return run.info.run_id
