"""Permutation importance for the LightGBM quantile Volume Model
(``quantile_lightgbm``): how much the validation MAE rises when one feature is
shuffled."""

from __future__ import annotations

from collections.abc import Callable

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.inspection import permutation_importance

IMPORTANCE_ROWS = 100_000  # validation rows sampled per permutation
IMPORTANCE_REPEATS = 5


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
