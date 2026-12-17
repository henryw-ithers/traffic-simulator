"""The LightGBM quantile Volume Model (issue #18): one LightGBM model per
quantile in the Model Config's band, objective ``quantile``.

Select, then refit, like the baseline: each quantile's model trains on
``label_examples``'s ``training`` set with early stopping on ``validation`` and
predicts validation; a refit on training and validation, for the best iteration
count, predicts the location and time test sets. Test set, ``unused`` and
``confirmation`` rows never reach a fit, and Confirmation Set rows are never
predicted (issue #27). Text features are LightGBM categoricals over the values in
training and validation. At location test intersections the
``HISTORY_COLUMNS`` (``years_since_last_count`` and the lag) are blanked: they
must look never counted. In selection they are blanked at validation
intersections too, so validation rehearses the location test; the refit learns
from validation's counts, so there validation intersections keep their history
(time test rows there included), and the same-street neighbour features come
from the ``refit_`` columns, whose neighbours may be validation intersections.
With the Model Config's ``target_transform``
``sqrt`` (issue #39) every model, selection and refit, learns the square root
of the volume, and each prediction is clipped at 0 and squared back to
vehicles before anything else reads it. The three predictions are sorted per
row so q10 <= q50 <= q90.

Permutation importance (``importance.mae_importance``): the validation q50
model's increase in MAE on the validation set when one feature is shuffled
(seeded). The refit models are saved, and read back by ``predict``, in
``saved_model``; ``predict`` prepares rows with this module's
``labelled_examples`` and ``feature_matrix``, as the refit did.

``only`` fits one quantile's selection model alone, writes validation rows
only (all three columns set to its prediction), and never refits or predicts
the test sets: ``q50`` for feature selection, any quantile for the settings
search (``search``, issue #51), which also passes its own LightGBM
``callbacks`` and skips ``importance``. With ``only`` ``q50`` and ``confirm``
(issue #36) it also predicts the Confirmation Set's rows with that q50 model,
history blanked as at validation's unseen intersections; they still never
reach a fit or early stopping.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd

from traffic_sim.evaluate import QUANTILE_COLUMNS
from traffic_sim.importance import mae_importance
from traffic_sim.model_config import HISTORY_COLUMNS, PANDEMIC_START, ModelConfig
from traffic_sim.raw import BuildError
from traffic_sim.split import (
    CONFIRMATION,
    TRAINING,
    UNUSED,
    VALIDATION,
    Split,
    label_examples,
    load_split,
    require_examples,
)
from traffic_sim.staging import sql_string

REFIT_NEIGHBOURS = ["street_neighbour_volume", "street_neighbour_km"]
"""Features whose ``refit_`` column (see ``examples``) the refit reads instead."""


def blank_history(
    x: pd.DataFrame,
    frame: pd.DataFrame,
    config: ModelConfig,
    unseen_ids: set,
    fit_rows: pd.Series,
) -> pd.DataFrame:
    """Blank ``x``'s history columns where the model must not see history.

    ``frame`` has ``never_counted`` and ``intersection``. Blanked at
    never-counted (location test) intersections and at ``unseen_ids``, and on
    ``fit_rows`` at the Model Config's ``history_mask_share`` of their
    intersections (seeded). Selection passes the validation intersections and
    the training rows; the refit for the test sets passes none and the
    training and validation rows, since it learns from validation's counts.
    """
    history = [c for c in HISTORY_COLUMNS if c in x]
    unseen = frame.never_counted | frame.intersection.isin(unseen_ids)
    x.loc[unseen, history] = np.nan
    if config.history_mask_share:
        pool = np.sort(frame.intersection[fit_rows].unique())
        drawn_ids = np.random.default_rng(config.seed).choice(
            pool, round(config.history_mask_share * len(pool)), replace=False
        )
        x.loc[fit_rows & frame.intersection.isin(drawn_ids), history] = np.nan
    return x


def volume_from(config: ModelConfig) -> Callable[[np.ndarray], np.ndarray]:
    """The way from a model's predictions back to vehicles: with
    ``target_transform`` ``sqrt``, clipped at 0 and squared."""
    if config.sqrt_target:
        return lambda p: np.square(np.clip(p, 0, None))
    return np.asarray


def early_stopping_from(
    patience: int, min_rounds: int, min_delta: float = 0.0
) -> Callable[[lgb.callback.CallbackEnv], None]:
    """LightGBM's early stopping, except that it may not stop before round
    ``min_rounds``: the best iteration is still tracked from round 1, and a
    stop the patience rule calls earlier is ignored until then. A round is a
    new best only if it beats the last best by more than ``min_delta``
    (LightGBM's ``min_delta``, in the metric's units). The callback's
    ``rounds`` is how many rounds the fit trained (LightGBM keeps only the
    trees up to the best iteration)."""
    plain = lgb.early_stopping(patience, verbose=False, min_delta=min_delta)

    def callback(env: lgb.callback.CallbackEnv) -> None:
        callback.rounds = env.iteration + 1
        try:
            plain(env)
        except lgb.callback.EarlyStopException:
            if env.iteration + 1 >= min_rounds:
                raise

    callback.order = plain.order
    return callback


def pinball_min_delta(
    config: ModelConfig, volume: np.ndarray, weight: np.ndarray
) -> float:
    """Early stopping's ``min_delta`` for the Model Config's minimum
    improvement, which is in vehicles of validation MAE; ``volume`` and
    ``weight`` are the validation rows' volumes and early-stopping weights.

    Early stopping measures the weighted pinball loss, which for q50 is half
    the absolute error: with target ``none``, ``min_delta`` is half the
    minimum improvement. With ``sqrt`` the loss is in square-root units. To
    first order, |m - c| = |sqrt(m) - sqrt(c)| * (sqrt(m) + sqrt(c)), about
    2 * sqrt(c) * |sqrt(m) - sqrt(c)|; taking the error in square roots as
    unrelated to sqrt(c), the MAE is about 2 * mean(sqrt(c)) times the mean
    error in square roots. So an improvement of d vehicles of MAE is one of
    d / (2 * mean(sqrt(c))) in square roots, and half that in pinball loss:
    ``min_delta = d / (4 * mean(sqrt(c)))``, the mean weighted like the loss.
    The q10 and q90 models, which have no MAE, stop on the same ``min_delta``.
    """
    min_delta = config.early_stopping_min_improvement / 2
    if config.sqrt_target and min_delta:
        min_delta /= 2 * np.average(np.sqrt(volume), weights=weight)
    return float(min_delta)


def labelled_examples(
    con: duckdb.DuckDBPyConnection,
    examples: Path,
    split: Split,
    config: ModelConfig,
) -> tuple[dict[str, str], list[str]]:
    """Create table ``labelled`` on ``con``: ``examples`` labelled with
    ``split``'s sets (``label_examples``), numbered in ``row_id``. Returns
    the same-street neighbour features the refit swaps for their ``refit_``
    column, and the columns to read: the features, then those ``refit_``
    columns. Raises BuildError if one is missing."""
    label_examples(con, examples, split).create_view("examples")
    con.execute("""CREATE TABLE labelled AS
        SELECT row_number() OVER () AS row_id, * FROM examples""")
    present = set(con.table("labelled").columns)
    refit_columns = {c: f"refit_{c}" for c in REFIT_NEIGHBOURS if c in config.features}
    needed = config.features + list(refit_columns.values())
    if missing := [f for f in needed if f not in present]:
        raise BuildError(f"{examples} has no column {', '.join(missing)}")
    return refit_columns, list(dict.fromkeys(needed))


def feature_matrix(
    frame: pd.DataFrame,
    config: ModelConfig,
    swap: dict[str, str],
    unseen_ids: set,
    fit_rows: pd.Series,
    category_rows: pd.Series | None,
) -> pd.DataFrame:
    """The Model Config's features from ``frame``, as a model reads them.

    Each feature in ``swap`` is read from its column there (the refit's
    ``refit_`` neighbours); history is blanked by ``blank_history`` with
    ``unseen_ids`` and ``fit_rows``. Numbers become floats. A text feature
    becomes a categorical over its values on ``category_rows``, or, with
    None, over its own values, which LightGBM recodes to a saved model's
    categories (``saved_model.predict``)."""
    x = frame[config.features].copy()
    for column, swapped in swap.items():
        x[column] = frame[swapped]
    x = blank_history(x, frame, config, unseen_ids, fit_rows)
    for column in config.features:
        if pd.api.types.is_numeric_dtype(x[column]):
            x[column] = x[column].to_numpy(dtype=float, na_value=np.nan)
        elif category_rows is not None:
            known = sorted(x.loc[category_rows, column].dropna().unique())
            x[column] = pd.Categorical(x[column], categories=known)
        else:
            x[column] = x[column].astype("category")
    return x


@dataclass(frozen=True)
class LightGBMResult:
    """What a ``quantile_lightgbm`` fit reports besides its predictions."""

    # permutation importance (``mae_importance``); None without a q50 model or
    # with ``importance`` False
    importance: pd.DataFrame | None
    best_iteration: dict[str, int]  # per quantile
    rounds_trained: dict[str, int]  # per quantile, by its selection fit
    # the q50 (or ``only``) selection model's validation loss (LightGBM's
    # quantile metric, the weighted pinball loss) at every round it trained,
    # columns ``round`` and ``validation_pinball_loss`` (issue #39)
    curve: pd.DataFrame
    min_delta: float  # early stopping's, from ``pinball_min_delta``
    # per quantile, the refit model that predicted the test sets; empty with
    # ``only`` or without test rows (issue #37)
    refit_models: dict[str, lgb.Booster]


def quantile_lightgbm(
    examples: Path,
    config: ModelConfig,
    out: Path,
    only: str | None = None,
    confirm: bool = False,
    importance: bool = True,
    callbacks: Sequence[Callable[[lgb.callback.CallbackEnv], None]] = (),
) -> LightGBMResult:
    """Write the predictions table to ``out``. Raises BuildError if an
    input or feature is missing, or if ``confirm`` is set without ``only``
    ``q50`` or a Confirmation Set. ``callbacks`` join early stopping in the
    selection fits.
    """
    require_examples(examples)
    split = load_split(config.split)
    if confirm and not (only == "q50" and split.confirmation):
        raise BuildError("--confirm needs --q50-only and a Confirmation Set")
    validation_ids = set(split.validation_ids)
    confirmation_ids = set(split.confirmation.ids) if confirm else set()
    left_out = [UNUSED] + ([] if confirm else [CONFIRMATION])
    con = duckdb.connect()
    refit_columns, needed = labelled_examples(con, examples, split, config)
    columns = ", ".join(needed)
    frame = con.sql(f"""SELECT row_id, split_set, never_counted, count_date, volume,
            centreline_intersection_id AS intersection, {columns}
        FROM labelled WHERE split_set NOT IN ({", ".join(map(sql_string, left_out))})
        ORDER BY row_id""").df()

    fit_sets = frame.split_set.isin([TRAINING, VALIDATION])
    if (frame.count_date[fit_sets] >= pd.Timestamp(split.cut_off)).any():
        raise BuildError("a training or validation example is on or after the cut-off")
    train, valid = frame.split_set == TRAINING, frame.split_set == VALIDATION
    test = ~fit_sets & (only is None)
    confirmation = frame.split_set == CONFIRMATION

    # selection: validation (and the Confirmation Set) look unseen
    unseen = validation_ids | confirmation_ids
    x = feature_matrix(frame, config, {}, unseen, train, fit_sets)
    x_refit = (
        feature_matrix(frame, config, refit_columns, set(), fit_sets, fit_sets)
        if test.any()
        else x
    )
    y = frame.volume.to_numpy(dtype=float)
    if config.sqrt_target and (y[fit_sets] < 0).any():
        raise BuildError("target_transform sqrt needs non-negative volumes")
    weight = np.ones(len(frame))
    pandemic = frame.count_date.between(
        pd.Timestamp(PANDEMIC_START), pd.Timestamp(config.pandemic_end)
    )
    weight[pandemic.to_numpy(bool)] = config.pandemic_weight

    params = dict(config.hyperparameters) | config.typed_parameters
    # stopping scaled to the learning rate (issue #49); unscaled at 0.1
    rounds, patience = config.num_boost_round, config.scaled_early_stopping_rounds
    if "force_row_wise" not in params:
        params.setdefault("force_col_wise", True)  # deterministic needs one
    params |= {"objective": "quantile", "random_state": config.seed,
               "deterministic": True, "verbosity": -1}  # fmt: skip

    # the target the models learn, and the way back to vehicles
    to_volume = volume_from(config)
    if config.sqrt_target:
        target = np.sqrt(y, where=fit_sets.to_numpy(), out=np.zeros_like(y))
    else:
        target = y

    def fit(
        x: pd.DataFrame, rows: pd.Series, alpha: float, n: int, **kwargs
    ) -> lgb.LGBMRegressor:
        model = lgb.LGBMRegressor(n_estimators=n, alpha=alpha, **params)
        return model.fit(x[rows], target[rows], sample_weight=weight[rows], **kwargs)

    min_delta = pinball_min_delta(config, y[valid], weight[valid])
    predicted = np.zeros((len(frame), len(QUANTILE_COLUMNS)))
    best: dict[str, int] = {}
    trained: dict[str, int] = {}
    refit_models: dict[str, lgb.Booster] = {}
    for i, (name, alpha) in enumerate(
        zip(QUANTILE_COLUMNS, config.quantiles, strict=True)
    ):
        if only and name != only:
            continue
        stopping = early_stopping_from(
            patience, config.scaled_early_stopping_min_rounds, min_delta
        )
        selected = fit(
            x,
            train,
            alpha,
            rounds,
            eval_X=(x[valid],),
            eval_y=(target[valid],),
            eval_sample_weight=[weight[valid]],
            callbacks=[stopping, *callbacks],
        )
        trained[name] = stopping.rounds
        # best_iteration_ is 0 if early stopping never triggered a best
        best[name] = selected.best_iteration_ or rounds
        predicted[valid, i] = to_volume(selected.predict(x[valid]))
        if test.any():
            refit = fit(x_refit, fit_sets, alpha, best[name])
            predicted[test, i] = to_volume(refit.predict(x_refit[test]))
            refit_models[name] = refit.booster_
        if name == (only or "q50"):
            losses = selected.evals_result_["valid_0"]["quantile"]
            curve = pd.DataFrame(
                {
                    "round": np.arange(1, len(losses) + 1),
                    "validation_pinball_loss": losses,
                }
            )
        if name == "q50":
            median_model = selected
            if confirmation.any():
                predicted[confirmation, i] = to_volume(
                    selected.predict(x[confirmation])
                )
    if only:
        predicted[:] = predicted[:, [QUANTILE_COLUMNS.index(only)]]
    predicted.sort(axis=1)

    preds = pd.DataFrame(predicted, columns=QUANTILE_COLUMNS)
    preds.insert(0, "row_id", frame.row_id.to_numpy())
    preds = preds[
        (valid | test | confirmation).to_numpy()
    ]  # noqa: F841 (read by DuckDB)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"""
        COPY (
            SELECT {sql_string(config.name)} AS model, l.split_set AS test_set,
                l.* EXCLUDE (row_id, split_set), p.* EXCLUDE (row_id)
            FROM labelled AS l JOIN preds AS p ON p.row_id = l.row_id
            ORDER BY count_id, hour, approach, movement
        ) TO {sql_string(out)} (FORMAT parquet)
        """)

    shuffled = None
    if importance and "q50" in best:
        shuffled = mae_importance(
            median_model,
            x[valid],
            y[valid.to_numpy()],
            config.features,
            config.seed,
            to_volume=to_volume,
        )
    return LightGBMResult(shuffled, best, trained, curve, min_delta, refit_models)
