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

Permutation importance: the validation q50 model's increase in MAE on the
validation set when one feature is shuffled (seeded).

``q50_only`` is for feature selection: it fits the q50 model alone, writes
validation rows only (q10 and q90 set to q50), and never refits or predicts
the test sets. With ``confirm`` (issue #36) it also predicts the Confirmation
Set's rows with that q50 model, history blanked as at validation's unseen
intersections; they still never reach a fit or early stopping.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.inspection import permutation_importance

from traffic_sim.evaluate import QUANTILE_COLUMNS
from traffic_sim.model_config import (
    HISTORY_COLUMNS,
    PANDEMIC_START,
    ModelConfig,
    load_model_config,
)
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
    # per quantile, the refit model that predicted the test sets; empty with
    # ``q50_only`` or without test rows (issue #37)
    refit_models: dict[str, lgb.Booster]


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
    if config.sqrt_target and (y[fit_sets] < 0).any():
        raise BuildError("target_transform sqrt needs non-negative volumes")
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
            eval_y=(target[valid],),
            eval_sample_weight=[weight[valid]],
            callbacks=[stopping],
        )
        trained[name] = stopping.rounds
        # best_iteration_ is 0 if early stopping never triggered a best
        best[name] = selected.best_iteration_ or rounds
        predicted[valid, i] = to_volume(selected.predict(x[valid]))
        if test.any():
            refit = fit(x_refit, fit_sets, alpha, best[name])
            predicted[test, i] = to_volume(refit.predict(x_refit[test]))
            refit_models[name] = refit.booster_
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
                predicted[confirmation, i] = to_volume(
                    selected.predict(x[confirmation])
                )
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
        median_model,
        x[valid],
        y[valid.to_numpy()],
        config.features,
        config.seed,
        to_volume=to_volume,
    )
    return LightGBMResult(importance, best, trained, curve, min_delta, refit_models)


def mae_importance(
    model: lgb.LGBMRegressor,
    x: pd.DataFrame,
    y: np.ndarray,
    features: list[str],
    seed: int,
    rows: int = IMPORTANCE_ROWS,
    to_volume: Callable[[np.ndarray], np.ndarray] = np.asarray,
) -> pd.DataFrame:
    """Permutation importance: how much MAE rises when one feature is shuffled.
    ``to_volume`` turns the model's predictions into vehicles (the square for
    a ``sqrt`` target), so the MAE is in vehicles.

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
        scoring=lambda model, xs, ys: -np.mean(
            np.abs(to_volume(model.predict(xs)) - ys)
        ),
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


SAVED_CONFIG = "config.yaml"
SAVED_SPLIT = "split.yaml"


def save_models(
    models: dict[str, lgb.Booster], config_path: Path, split: Path, model_dir: Path
) -> list[Path]:
    """Save a full run's refit models to ``model_dir``: one LightGBM text model
    file per quantile (``q10.txt``, ``q50.txt``, ``q90.txt``; each holds its
    feature names and the categories its text features were coded with), with
    byte copies of the Model Config (``config.yaml``) and its split file
    (``split.yaml``), which ``predict`` reads for the target transform and the
    location test intersections. Returns the files written (issue #37)."""
    model_dir = Path(model_dir)
    model_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, booster in models.items():
        booster.save_model(model_dir / f"{name}.txt")
        written.append(model_dir / f"{name}.txt")
    for source, saved in [(config_path, SAVED_CONFIG), (split, SAVED_SPLIT)]:
        (model_dir / saved).write_bytes(Path(source).read_bytes())
        written.append(model_dir / saved)
    return written


def load_saved_config(model_dir: Path) -> ModelConfig:
    """The Model Config saved with the models, its split the saved copy."""
    model_dir = Path(model_dir)
    if not (model_dir / SAVED_CONFIG).is_file():
        raise BuildError(f"no saved model at {model_dir} (no {SAVED_CONFIG})")
    config = load_model_config(model_dir / SAVED_CONFIG)
    config.split = model_dir / SAVED_SPLIT
    return config


def predict(model_dir: Path, examples: Path, out: Path) -> int:
    """Predict every row of ``examples`` (a table with the examples' columns)
    with the refit models saved in ``model_dir`` and write it to ``out`` with
    ``model``, ``q10``, ``q50`` and ``q90`` columns. Returns the rows written.

    The rows are read as the refit read the test sets: the same-street
    neighbour features from the ``refit_`` columns, history blanked at the
    split's location test intersections, text features coded with the
    categories saved in each model file (a value it never saw is unknown).
    Predictions go back to vehicles as in training (squared, clipped at 0,
    for ``sqrt``) and are sorted per row so q10 <= q50 <= q90. Raises
    BuildError if the model or a feature is missing (issue #37)."""
    config = load_saved_config(model_dir)
    split = load_split(config.split)
    require_examples(examples)
    con = duckdb.connect()
    label_examples(con, examples, split).create_view("examples")
    con.execute("""CREATE TABLE labelled AS
        SELECT row_number() OVER () AS row_id, * FROM examples""")
    refit_columns = {c: f"refit_{c}" for c in REFIT_NEIGHBOURS if c in config.features}
    needed = config.features + list(refit_columns.values())
    present = set(con.table("labelled").columns)
    if missing := [f for f in needed if f not in present]:
        raise BuildError(f"{examples} has no column {', '.join(missing)}")
    frame = con.sql(f"""SELECT row_id, never_counted,
            centreline_intersection_id AS intersection,
            {", ".join(dict.fromkeys(needed))}
        FROM labelled ORDER BY row_id""").df()
    x = frame[config.features].copy()
    for column, refit_column in refit_columns.items():
        x[column] = frame[refit_column]
    no_fit = pd.Series(False, index=frame.index)
    x = blank_history(x, frame, config, set(), no_fit)
    for column in config.features:
        if pd.api.types.is_numeric_dtype(x[column]):
            x[column] = x[column].to_numpy(dtype=float, na_value=np.nan)
        else:  # recoded to the model file's categories by LightGBM
            x[column] = x[column].astype("category")
    to_volume = volume_from(config)
    predicted = np.zeros((len(frame), len(QUANTILE_COLUMNS)))
    for i, name in enumerate(QUANTILE_COLUMNS):
        model_file = Path(model_dir) / f"{name}.txt"
        if not model_file.is_file():
            raise BuildError(f"no {name} model at {model_file}")
        predicted[:, i] = to_volume(lgb.Booster(model_file=model_file).predict(x))
    predicted.sort(axis=1)
    preds = pd.DataFrame(predicted, columns=QUANTILE_COLUMNS)  # noqa: F841
    preds.insert(0, "row_id", frame.row_id.to_numpy())
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"""
        COPY (
            SELECT {sql_string(config.name)} AS model,
                l.* EXCLUDE (row_id, split_set, never_counted), p.* EXCLUDE (row_id)
            FROM labelled AS l JOIN preds AS p ON p.row_id = l.row_id
            ORDER BY l.row_id
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    return len(frame)
