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
The three predictions are sorted per row so
q10 <= q50 <= q90.

Permutation importance: the validation q50 model's increase in MAE on the
validation set when one feature is shuffled (seeded).

``q50_only`` is for feature selection: it fits the q50 model alone, writes
validation rows only (q10 and q90 set to q50), and never refits or predicts
the test sets. With ``confirm`` (issue #36) it also predicts the Confirmation
Set's rows with that q50 model, history blanked as at validation's unseen
intersections; they still never reach a fit or early stopping.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.inspection import permutation_importance

from traffic_sim.evaluate import QUANTILE_COLUMNS
from traffic_sim.model_config import HISTORY_COLUMNS, PANDEMIC_START, ModelConfig
from traffic_sim.raw import BuildError
from traffic_sim.split import (
    CONFIRMATION,
    TRAINING,
    UNUSED,
    VALIDATION,
    label_examples,
    load_split,
    require_examples,
)
from traffic_sim.staging import sql_string

IMPORTANCE_ROWS = 100_000  # validation rows sampled per permutation
IMPORTANCE_REPEATS = 5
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


def early_stopping_from(patience: int, min_rounds: int, min_delta: float = 0.0):
    """LightGBM's early stopping, except that it may not stop before round
    ``min_rounds``: the best iteration is still tracked from round 1, and a
    stop the patience rule calls earlier is ignored until then. A round is a
    new best only if it beats the last best by more than ``min_delta``
    (LightGBM's ``min_delta``, in the metric's units). The callback's
    ``rounds`` is how many rounds the fit trained (LightGBM keeps only the
    trees up to the best iteration)."""
    plain = lgb.early_stopping(patience, verbose=False, min_delta=min_delta)

    def callback(env) -> None:
        callback.rounds = env.iteration + 1
        try:
            plain(env)
        except lgb.callback.EarlyStopException:
            if env.iteration + 1 >= min_rounds:
                raise

    callback.order = plain.order
    return callback


def pinball_min_delta(config: ModelConfig) -> float:
    """Early stopping's ``min_delta`` for the Model Config's minimum
    improvement, which is in vehicles of validation MAE.

    Early stopping measures the (weighted) pinball loss, which for q50 is half
    the absolute error: so ``min_delta`` is half the minimum improvement. The
    q10 and q90 models, which have no MAE, stop on the same ``min_delta``.
    """
    return config.early_stopping_min_improvement / 2


@dataclass(frozen=True)
class LightGBMResult:
    """What a ``quantile_lightgbm`` fit reports besides its predictions."""

    importance: pd.DataFrame  # permutation importance (``mae_importance``)
    best_iteration: dict[str, int]  # per quantile
    rounds_trained: dict[str, int]  # per quantile, by its selection fit
    # the q50 selection model's validation loss (LightGBM's quantile metric,
    # the weighted pinball loss) at every round it trained, columns ``round``
    # and ``validation_pinball_loss`` (issue #39)
    curve: pd.DataFrame
    min_delta: float  # early stopping's, from ``pinball_min_delta``


def quantile_lightgbm(
    examples: Path,
    config: ModelConfig,
    out: Path,
    q50_only: bool = False,
    confirm: bool = False,
) -> LightGBMResult:
    """Write the predictions table to ``out``. Raises BuildError if an
    input or feature is missing, or if ``confirm`` is set without ``q50_only``
    or a Confirmation Set.
    """
    require_examples(examples)
    split = load_split(config.split)
    if confirm and not (q50_only and split.confirmation):
        raise BuildError("--confirm needs --q50-only and a Confirmation Set")
    validation_ids = set(split.validation_ids)
    confirmation_ids = set(split.confirmation.ids) if confirm else set()
    left_out = [UNUSED] + ([] if confirm else [CONFIRMATION])
    con = duckdb.connect()
    label_examples(con, examples, split).create_view("examples")
    con.execute("""CREATE TABLE labelled AS
        SELECT row_number() OVER () AS row_id, * FROM examples""")
    present = set(con.table("labelled").columns)
    refit_columns = {c: f"refit_{c}" for c in REFIT_NEIGHBOURS if c in config.features}
    needed = config.features + list(refit_columns.values())
    if missing := [f for f in needed if f not in present]:
        raise BuildError(f"{examples} has no column {', '.join(missing)}")
    columns = ", ".join(dict.fromkeys(needed))
    frame = con.sql(f"""SELECT row_id, split_set, never_counted, count_date, volume,
            centreline_intersection_id AS intersection, {columns}
        FROM labelled WHERE split_set NOT IN ({", ".join(map(sql_string, left_out))})
        ORDER BY row_id""").df()

    fit_sets = frame.split_set.isin([TRAINING, VALIDATION])
    if (frame.count_date[fit_sets] >= pd.Timestamp(split.cut_off)).any():
        raise BuildError("a training or validation example is on or after the cut-off")
    train, valid = frame.split_set == TRAINING, frame.split_set == VALIDATION
    test = ~fit_sets & (not q50_only)
    confirmation = frame.split_set == CONFIRMATION

    def matrix(unseen_ids: set, fit_rows: pd.Series, refit: bool) -> pd.DataFrame:
        x = frame[config.features].copy()
        for column, refit_column in refit_columns.items() if refit else ():
            x[column] = frame[refit_column]
        x = blank_history(x, frame, config, unseen_ids, fit_rows)
        for column in config.features:
            if pd.api.types.is_numeric_dtype(x[column]):
                x[column] = x[column].to_numpy(dtype=float, na_value=np.nan)
            else:
                known = sorted(x.loc[fit_sets, column].dropna().unique())
                x[column] = pd.Categorical(x[column], categories=known)
        return x

    # selection: validation (and the Confirmation Set) look unseen
    x = matrix(validation_ids | confirmation_ids, train, False)
    x_refit = matrix(set(), fit_sets, True) if test.any() else x
    y = frame.volume.to_numpy(dtype=float)
    weight = np.ones(len(frame))
    pandemic = frame.count_date.between(
        pd.Timestamp(PANDEMIC_START), pd.Timestamp(config.pandemic_end)
    )
    weight[pandemic.to_numpy(bool)] = config.pandemic_weight

    params = dict(config.hyperparameters)
    rounds, patience = config.num_boost_round, config.early_stopping_rounds
    if "force_row_wise" not in params:
        params.setdefault("force_col_wise", True)  # deterministic needs one
    params |= {"objective": "quantile", "random_state": config.seed,
               "deterministic": True, "verbosity": -1}  # fmt: skip

    def fit(
        x: pd.DataFrame, rows: pd.Series, alpha: float, n: int, **kwargs
    ) -> lgb.LGBMRegressor:
        model = lgb.LGBMRegressor(n_estimators=n, alpha=alpha, **params)
        return model.fit(x[rows], y[rows], sample_weight=weight[rows], **kwargs)

    min_delta = pinball_min_delta(config)
    predicted = np.zeros((len(frame), len(QUANTILE_COLUMNS)))
    best: dict[str, int] = {}
    trained: dict[str, int] = {}
    for i, (name, alpha) in enumerate(
        zip(QUANTILE_COLUMNS, config.quantiles, strict=True)
    ):
        if q50_only and name != "q50":
            continue
        stopping = early_stopping_from(
            patience, config.early_stopping_min_rounds, min_delta
        )
        selected = fit(
            x,
            train,
            alpha,
            rounds,
            eval_X=(x[valid],),
            eval_y=(y[valid],),
            eval_sample_weight=[weight[valid]],
            callbacks=[stopping],
        )
        trained[name] = stopping.rounds
        # best_iteration_ is 0 if early stopping never triggered a best
        best[name] = selected.best_iteration_ or rounds
        predicted[valid, i] = selected.predict(x[valid])
        if test.any():
            refit = fit(x_refit, fit_sets, alpha, best[name])
            predicted[test, i] = refit.predict(x_refit[test])
        if name == "q50":
            median_model = selected
            losses = selected.evals_result_["valid_0"]["quantile"]
            curve = pd.DataFrame(
                {
                    "round": np.arange(1, len(losses) + 1),
                    "validation_pinball_loss": losses,
                }
            )
            if confirmation.any():
                predicted[confirmation, i] = selected.predict(x[confirmation])
    if q50_only:
        predicted[:, [0, 2]] = predicted[:, [1]]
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

    importance = mae_importance(
        median_model, x[valid], y[valid.to_numpy()], config.features, config.seed
    )
    return LightGBMResult(importance, best, trained, curve, min_delta)


def mae_importance(
    model,
    x: pd.DataFrame,
    y: np.ndarray,
    features: list[str],
    seed: int,
    rows: int = IMPORTANCE_ROWS,
) -> pd.DataFrame:
    """Permutation importance: how much MAE rises when one feature is shuffled.

    The unshuffled model and every shuffle are scored on the same seeded sample
    of ``rows`` rows. (scikit-learn's ``max_samples`` scores the unshuffled
    model on all rows and the shuffles on a sample, which offsets every value
    by the gap between the two MAEs; found 2026-12-10.)"""
    if len(x) > rows:
        keep = np.sort(np.random.default_rng(seed).choice(len(x), rows, replace=False))
        x, y = x.iloc[keep], y[keep]
    result = permutation_importance(
        model,
        x,
        y,
        scoring=lambda model, xs, ys: -np.mean(np.abs(model.predict(xs) - ys)),
        n_repeats=IMPORTANCE_REPEATS,
        random_state=seed,
    )
    return pd.DataFrame(
        {
            "feature": features,
            "mae_increase_mean": result.importances_mean,
            "mae_increase_std": result.importances_std,
        }
    ).sort_values("mae_increase_mean", ascending=False, ignore_index=True)
