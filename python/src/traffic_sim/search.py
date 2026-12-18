"""``traffic-sim search SETTINGS`` (issue #51, ADR-0018): search one quantile
model's LightGBM settings with Optuna, and write the winner as a Model Config.

A search settings file names a base Model Config (its features, stopping,
target and seed are kept), the quantile searched (``q10``, ``q50`` or ``q90``,
each on its own pinball loss), the ranges, the time budget, the sampler's
seed and the pruning candidates. Each try is one ``quantile_lightgbm`` fit of
that quantile alone (``only``), scored by its validation pinball loss at its
best round; tries run one at a time, chosen by Optuna's seeded TPE sampler.

Pruning (spec #40, user stories 53 and 54): the first ``uncut_tries`` tries
run uncut and report their validation loss at every candidate round. The
pruning point is then the earliest candidate where their ranking agrees with
their final ranking (Spearman rank correlation at least
``min_rank_correlation``) and the eventual best try isn't in the worst
quarter; never, if no candidate qualifies. Each later try is checked once, at
the pruning point, against the finished tries' losses there, and stopped if
it is in the worst quarter. Candidates and the point are rounds at learning
rate 0.1: a try at learning rate ``lr`` is checked at round point x 0.1 / lr,
as its stopping is scaled (``ModelConfig.stopping_scale``).

The time budget stops the running try too, at its next round. Such a try is
recorded as failed, with ``stopped_by_budget_at_round``: it has no result, and
neither the pruning point nor the pruning check reads it. A budget that runs
out before any try finishes leaves no winner.

Records, in the output folder: the Optuna study (``study.db``, SQLite), which
a rerun with the same settings file resumes, the time budget counting the
tries already run; each try's validation curve (``curves/``); and the winner
(``winner.yaml``). In MLflow the search is a run, and each try a child run
with its settings, loss and curve.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from pathlib import Path
from time import monotonic
from typing import Literal

import lightgbm as lgb
import mlflow
import numpy as np
import optuna
import pandas as pd
import yaml
from optuna.storages import RDBStorage
from optuna.study import MaxTrialsCallback
from optuna.trial import FrozenTrial, Trial, TrialState
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from traffic_sim.model_config import (
    TYPED_PARAMETERS,
    ModelConfig,
    load_model_config,
)
from traffic_sim.quantile_lightgbm import quantile_lightgbm
from traffic_sim.raw import BuildError
from traffic_sim.split import require_examples
from traffic_sim.train import use_mlflow

STUDY_FILE = "study.db"
WINNER_FILE = "winner.yaml"
POINT = "pruning_point"  # study attribute: absent until the uncut tries finish
SEARCHED_HYPERPARAMETERS = [
    "num_leaves",
    "min_data_in_leaf",
    "feature_fraction",
    "lambda_l2",
]
"""Searched settings a Model Config holds in ``hyperparameters``; the other
three (learning rate, bagging, L1) are its typed fields (issue #49)."""
WHOLE_NUMBERS = {"num_leaves", "min_data_in_leaf"}


class BudgetSpent(Exception):
    """The search's time budget ran out while a try was training."""


class Range(BaseModel):
    model_config = ConfigDict(extra="forbid")

    low: float
    high: float
    log: bool = False  # searched evenly in the logarithm

    @model_validator(mode="after")
    def _check(self) -> Range:
        if not self.low < self.high:
            raise ValueError("low must be below high")
        if self.log and self.low <= 0:
            raise ValueError("a log range must start above 0")
        return self


class Ranges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    num_leaves: Range
    min_data_in_leaf: Range
    feature_fraction: Range
    bagging_fraction: Range
    lambda_l2: Range
    lambda_l1: Range
    learning_rate: Range

    @model_validator(mode="after")
    def _check(self) -> Ranges:
        for name in WHOLE_NUMBERS:
            r = getattr(self, name)
            if not (r.low.is_integer() and r.high.is_integer()):
                raise ValueError(f"{name} takes whole numbers")
        return self


class SearchSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)  # the study's, the search run's and winner's
    base_config: Path  # a lightgbm Model Config, relative to this file
    quantile: Literal["q10", "q50", "q90"]
    seed: int  # the TPE sampler's; each try trains with the base config's
    time_budget_hours: float = Field(gt=0)
    # stop after this many finished tries (for small checks); None: time only
    max_tries: int | None = Field(default=None, gt=0)
    uncut_tries: int = Field(default=10, ge=2)
    # rounds at learning rate 0.1, ascending
    pruning_candidates: list[int] = Field(min_length=1)
    min_rank_correlation: float = Field(default=0.9, ge=-1, le=1)
    bagging_freq: int = Field(default=1, ge=1)  # rows redrawn every this many trees
    ranges: Ranges

    @model_validator(mode="after")
    def _check(self) -> SearchSettings:
        if self.pruning_candidates != sorted(set(self.pruning_candidates)) or (
            self.pruning_candidates[0] < 1
        ):
            raise ValueError("pruning_candidates must be ascending rounds from 1")
        return self


def load_search_settings(path: Path) -> SearchSettings:
    """Read and validate a search settings file; its ``base_config`` resolves
    against the file's folder. Raises BuildError naming the file."""
    path = Path(path)
    if not path.is_file():
        raise BuildError(f"no search settings file at {path}")
    try:
        settings = SearchSettings.model_validate(
            yaml.safe_load(path.read_text("utf-8"))
        )
    except ValidationError as error:
        raise BuildError(f"{path}: invalid search settings: {error}") from error
    settings.base_config = (path.parent / settings.base_config).resolve()
    return settings


def try_config(
    base: ModelConfig, settings: SearchSettings, params: dict, name: str
) -> ModelConfig:
    """The base Model Config with a try's settings: the learning rate,
    bagging and L1 penalty as typed fields, so stopping scales with the
    learning rate, and the rest in ``hyperparameters``."""
    typed_names = set().union(*TYPED_PARAMETERS.values())
    # shortcut: replaces the searched hyperparameters by their own names only;
    # a base config setting one by a LightGBM alias would need that alias removed
    hyperparameters = {
        k: v for k, v in base.hyperparameters.items() if k not in typed_names
    } | {k: params[k] for k in SEARCHED_HYPERPARAMETERS}
    return ModelConfig.model_validate(
        base.model_dump()
        | {
            "name": name,
            "hyperparameters": hyperparameters,
            "learning_rate": params["learning_rate"],
            "bagging_fraction": params["bagging_fraction"],
            "bagging_freq": settings.bagging_freq,
            "lambda_l1": params["lambda_l1"],
        }
    )


def in_worst_quarter(loss: float, others: pd.Series) -> bool:
    """Whether ``loss`` is worse than three quarters of ``others``."""
    return bool(loss > np.percentile(others, 75))


def pruning_point(
    losses: pd.DataFrame, final: pd.Series, min_rank_correlation: float
) -> int | None:
    """The earliest candidate round (``losses``' columns, ascending; one row
    per uncut try) where the tries' losses rank them like their ``final``
    losses (Spearman correlation at least ``min_rank_correlation``) and the
    try with the best final loss isn't in the worst quarter of the others.
    None if no candidate qualifies: the ranking never settles."""
    best = final.idxmin()
    for candidate in losses.columns:
        at = losses[candidate]
        settled = at.corr(final, method="spearman") >= min_rank_correlation
        if settled and not in_worst_quarter(at[best], at.drop(best)):
            return int(candidate)
    return None


def loss_at(curve: pd.DataFrame, round_: int) -> float:
    """The validation loss at ``round_``, or at the last round trained if the
    try stopped before it."""
    return float(curve.validation_pinball_loss.iloc[min(round_, len(curve)) - 1])


def study_url(out_dir: Path) -> str:
    """The SQLite URL of the study file in ``out_dir``."""
    return f"sqlite:///{(Path(out_dir) / STUDY_FILE).resolve().as_posix()}"


def study_of(out_dir: Path) -> optuna.Study:
    """The Optuna study a search keeps in ``out_dir``."""
    return optuna.load_study(study_name=None, storage=study_url(out_dir))


def write_model_config(config: ModelConfig, path: Path, comment: str) -> None:
    """Write ``config`` as a Model Config file, its split relative to it."""
    fields = config.model_dump(mode="json", exclude_none=True)
    fields["split"] = Path(os.path.relpath(config.split, path.parent)).as_posix()
    path.write_text(
        f"# {comment}\n" + yaml.safe_dump(fields, sort_keys=False), encoding="utf-8"
    )


def search(
    settings_path: Path, examples: Path, out_dir: Path, mlflow_dir: Path
) -> Path:
    """Run, or resume, the search ``settings_path`` describes, keeping its
    study, curves and winner in ``out_dir`` and logging it to the MLflow store
    in ``mlflow_dir``. Returns the winner's Model Config file. Raises
    BuildError on bad settings or input, a resume with a changed settings
    file, or no finished try."""
    settings_path, out_dir = Path(settings_path), Path(out_dir)
    settings = load_search_settings(settings_path)
    base = load_model_config(settings.base_config)
    if base.model != "lightgbm":
        raise BuildError(f"{settings.base_config} is not a lightgbm Model Config")
    # any settings it has for this quantile; the winner is for one model
    base = base.for_quantile(settings.quantile)
    for corner in ("low", "high"):  # every try's config must validate
        params = {k: getattr(r, corner) for k, r in settings.ranges}
        try:
            try_config(base, settings, params, settings.name)
        except ValidationError as error:
            raise BuildError(
                f"{settings_path}: a range's {corner} end: {error}"
            ) from error
    require_examples(examples)
    digest = hashlib.sha256(settings_path.read_bytes()).hexdigest()

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "curves").mkdir(exist_ok=True)
    storage = RDBStorage(study_url(out_dir))
    study = optuna.create_study(
        storage=storage,
        study_name=settings.name,
        direction="minimize",
        load_if_exists=True,
    )
    if study.user_attrs.get("settings_sha256", digest) != digest:
        raise BuildError(f"{out_dir} holds a search with other settings")
    study.set_user_attr("settings_sha256", digest)
    for t in study.get_trials(deepcopy=False, states=(TrialState.RUNNING,)):
        # a try cut off by an interrupted search; trial IDs have no public getter
        storage.set_trial_state_values(t._trial_id, TrialState.FAIL)
    # reseeded past the tries already run, so a resumed search doesn't redraw them
    study.sampler = optuna.samplers.TPESampler(seed=settings.seed + len(study.trials))
    ended = study.get_trials(
        deepcopy=False, states=(TrialState.COMPLETE, TrialState.PRUNED, TrialState.FAIL)
    )
    remaining = settings.time_budget_hours * 3600 - sum(
        (t.datetime_complete - t.datetime_start).total_seconds() for t in ended
    )
    counted = (TrialState.COMPLETE, TrialState.PRUNED)
    left = settings.max_tries is None or (
        len(study.get_trials(deepcopy=False, states=counted)) < settings.max_tries
    )

    def objective(trial: Trial) -> float:
        params = {
            name: (
                trial.suggest_int(name, int(r.low), int(r.high), log=r.log)
                if name in WHOLE_NUMBERS
                else trial.suggest_float(name, r.low, r.high, log=r.log)
            )
            for name, r in settings.ranges
        }
        config = try_config(
            base, settings, params, f"{settings.name}_try{trial.number}"
        )
        point = study.user_attrs.get(POINT, "uncut")
        trial.set_user_attr("uncut", point == "uncut")
        callbacks = []
        if isinstance(point, int):
            callbacks.append(pruning_check(trial, study, point, config.stopping_scale))
        callbacks.append(budget_check(trial, deadline))
        pruned = spent = False
        with mlflow.start_run(
            experiment_id=experiment_id, run_name=config.name, nested=True
        ):
            mlflow.log_params(
                params
                | {"try": trial.number, "uncut": point == "uncut",
                   "quantile": settings.quantile}  # fmt: skip
            )
            try:
                fitted = quantile_lightgbm(
                    examples,
                    config,
                    out_dir / "try_predictions.parquet",
                    only=settings.quantile,
                    importance=False,
                    callbacks=callbacks,
                )
            except BudgetSpent:
                spent = True
                mlflow.set_tag("state", "stopped by the time budget")
                mlflow.log_metric(
                    "stopped_at_round", trial.user_attrs["stopped_by_budget_at_round"]
                )
            except optuna.TrialPruned:
                pruned = True
                mlflow.set_tag("state", "pruned")
                mlflow.log_metrics(
                    {"pruned_at_round": trial.user_attrs["checked_at_round"],
                     "validation_pinball_loss_at_pruning":
                         trial.user_attrs["loss_at_pruning"]}  # fmt: skip
                )
            else:
                curve_file = out_dir / "curves" / f"try_{trial.number:04d}.parquet"
                fitted.curve.to_parquet(curve_file)
                best = fitted.best_iteration[settings.quantile]
                loss = loss_at(fitted.curve, best)
                if point == "uncut":
                    for candidate in settings.pruning_candidates:
                        at = max(1, round(candidate * config.stopping_scale))
                        trial.report(loss_at(fitted.curve, at), candidate)
                mlflow.set_tag("state", "complete")
                mlflow.log_metrics(
                    {"validation_pinball_loss": loss, "best_iteration": best,
                     "rounds_trained": fitted.rounds_trained[settings.quantile],
                     "early_stopping_min_delta":
                         fitted.min_delta[settings.quantile]}
                )  # fmt: skip
                mlflow.log_artifact(str(curve_file))
        if spent:
            study.stop()
            raise BudgetSpent
        if pruned:
            raise optuna.TrialPruned()
        return loss

    def decide_pruning_point(study: optuna.Study, _: FrozenTrial) -> None:
        done = study.get_trials(deepcopy=False, states=(TrialState.COMPLETE,))
        if POINT in study.user_attrs or len(done) < settings.uncut_tries:
            return
        index = [t.number for t in done]
        losses = pd.DataFrame(
            [t.intermediate_values for t in done], index=index
        ).reindex(columns=settings.pruning_candidates)
        final = pd.Series([t.value for t in done], index=index)
        point = pruning_point(losses, final, settings.min_rank_correlation)
        study.set_user_attr(POINT, point)
        mlflow.log_param(POINT, "none" if point is None else point)

    parent = study.user_attrs.get("mlflow_run_id")
    experiment_id = use_mlflow(mlflow_dir)
    resumed = {"run_id": parent} if parent else {"run_name": settings.name}
    with mlflow.start_run(experiment_id=experiment_id, **resumed) as run:
        if parent is None:
            study.set_user_attr("mlflow_run_id", run.info.run_id)
            mlflow.set_tags({"search": "true", "settings_sha256": digest})
            mlflow.log_params(
                {"quantile": settings.quantile, "search_seed": settings.seed,
                 "time_budget_hours": settings.time_budget_hours,
                 "base_config": settings.base_config.name}  # fmt: skip
            )
            mlflow.log_artifact(str(settings_path))
            mlflow.log_artifact(str(settings.base_config))
        deadline = monotonic() + remaining
        if remaining > 0 and left:
            study.optimize(
                objective,
                timeout=remaining,  # checked between tries; budget_check within one
                catch=(BudgetSpent,),
                n_jobs=1,
                callbacks=[decide_pruning_point]
                + (
                    [MaxTrialsCallback(settings.max_tries, states=counted)]
                    if settings.max_tries
                    else []
                ),
            )
        try:
            best = study.best_trial
        except ValueError as error:
            raise BuildError(f"the search in {out_dir} has no finished try") from error
        winner = out_dir / WINNER_FILE
        write_model_config(
            try_config(base, settings, best.params, settings.name),
            winner,
            f"Model Config (ADR-0015) written by the settings search"
            f" {settings.name} (issue #51): try {best.number} of"
            f" {len(study.trials)}, {settings.quantile} validation pinball loss"
            f" {best.value:.6g}.",
        )
        mlflow.log_metrics(
            {"best_validation_pinball_loss": best.value,
             "tries": len(study.get_trials(deepcopy=False, states=counted)),
             "pruned_tries": len(
                 study.get_trials(deepcopy=False, states=(TrialState.PRUNED,)))}
        )  # fmt: skip
        mlflow.log_artifact(str(winner))
    return winner


def budget_check(
    trial: Trial, deadline: float
) -> Callable[[lgb.callback.CallbackEnv], None]:
    """A LightGBM callback that stops the try (``BudgetSpent``) at the first
    round ending at or after ``deadline`` (``monotonic`` seconds)."""

    def callback(env: lgb.callback.CallbackEnv) -> None:
        if monotonic() >= deadline:
            trial.set_user_attr("stopped_by_budget_at_round", env.iteration + 1)
            raise BudgetSpent

    return callback


def pruning_check(
    trial: Trial, study: optuna.Study, point: int, stopping_scale: float
) -> Callable[[lgb.callback.CallbackEnv], None]:
    """A LightGBM callback that, at the round matching ``point`` (rounds at
    learning rate 0.1, so ``point`` x ``stopping_scale``), reports the try's
    validation loss and stops it if that is in the worst quarter of the
    finished tries' losses there."""
    at = max(1, round(point * stopping_scale))

    def callback(env: lgb.callback.CallbackEnv) -> None:
        if env.iteration + 1 != at:
            return
        loss = float(env.evaluation_result_list[0][2])
        trial.report(loss, point)
        trial.set_user_attr("checked_at_round", at)
        trial.set_user_attr("loss_at_pruning", loss)
        others = pd.Series(
            [
                t.intermediate_values[point]
                for t in study.get_trials(deepcopy=False, states=(TrialState.COMPLETE,))
                if point in t.intermediate_values
            ]
        )
        if len(others) and in_worst_quarter(loss, others):
            raise optuna.TrialPruned()

    return callback
