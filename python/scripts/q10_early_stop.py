"""Issue #28's q10 diagnosis: the q10 selection fit as ``quantile_lightgbm`` runs
it (training rows, early stopping on validation), with the validation loss
recorded every round, and the share of validation volumes below q10 at round
104 and at the best round. Validation only; no test row is read.

Run from ``python/`` on part 1's examples and split; ``PATIENCE`` overrides the
config's early_stopping_rounds (500 for the write-up):
``uv run python scripts/q10_early_stop.py EXAMPLES configs/lightgbm.yaml [PATIENCE]``.
"""

import sys
from pathlib import Path

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd

from traffic_sim.examples import PANDEMIC_START
from traffic_sim.model_config import load_model_config
from traffic_sim.quantile_lightgbm import blank_history
from traffic_sim.split import label_examples, load_split


def main(examples: Path, config_path: Path, patience: int | None) -> None:
    config = load_model_config(config_path)
    split = load_split(config.split)
    con = duckdb.connect()
    label_examples(con, examples, split).create_view("examples")
    frame = con.sql(f"""SELECT split_set, never_counted, count_date, volume,
            centreline_intersection_id AS intersection, {", ".join(config.features)}
        FROM examples WHERE split_set IN ('training', 'validation')""").df()
    train, valid = frame.split_set == "training", frame.split_set == "validation"
    x = blank_history(
        frame[config.features].copy(), frame, config, set(split.validation_ids), train
    )
    for c in config.features:
        if pd.api.types.is_numeric_dtype(x[c]):
            x[c] = x[c].to_numpy(dtype=float, na_value=np.nan)
        else:
            x[c] = pd.Categorical(x[c], categories=sorted(x[c].dropna().unique()))
    y = frame.volume.to_numpy(dtype=float)
    w = np.ones(len(frame))
    pandemic = frame.count_date.between(
        pd.Timestamp(PANDEMIC_START), pd.Timestamp(config.pandemic_end)
    )
    w[pandemic.to_numpy(bool)] = config.pandemic_weight
    params = dict(config.hyperparameters)
    params.setdefault("force_col_wise", True)
    params |= {"objective": "quantile", "random_state": config.seed,
               "deterministic": True, "verbosity": -1}  # fmt: skip
    evals: dict = {}
    model = lgb.LGBMRegressor(n_estimators=config.num_boost_round, alpha=0.1, **params)
    model.fit(
        x[train],
        y[train],
        sample_weight=w[train],
        eval_X=(x[valid],),
        eval_y=(y[valid],),
        eval_sample_weight=[w[valid]],
        callbacks=[
            lgb.early_stopping(patience or config.early_stopping_rounds, verbose=False),
            lgb.record_evaluation(evals),
        ],
    )
    curve = np.array(next(iter(next(iter(evals.values())).values())))
    print(f"best round {model.best_iteration_} of {len(curve)}")
    print("loss every 5 rounds from 96:", np.round(curve[95::5], 4).tolist())
    unseen = frame.intersection[valid].isin(split.validation_ids).to_numpy()
    yv = y[valid]
    for r in sorted({104, model.best_iteration_}):
        below = yv < model.predict(x[valid], num_iteration=r)
        print(
            f"round {r}: loss {curve[r - 1]:.4f}; share below q10: all "
            f"{below.mean():.3f}, unseen {below[unseen].mean():.3f}, 2024 "
            f"{below[~unseen].mean():.3f}; zero volumes below q10 at unseen "
            f"{(below & (yv == 0))[unseen].mean():.3f}"
        )


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        int(sys.argv[3]) if len(sys.argv) > 3 else None,
    )
