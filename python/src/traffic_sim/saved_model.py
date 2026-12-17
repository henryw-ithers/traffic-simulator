"""A full LightGBM run's saved refit models (issue #37): ``save_models``
writes them with the Model Config and split file they came from, and
``predict`` reads them back to predict a table of examples' rows the way the
refit read the test sets (``quantile_lightgbm.labelled_examples`` and
``feature_matrix``)."""

from __future__ import annotations

from pathlib import Path

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd
import yaml
from pydantic import ValidationError

from traffic_sim.evaluate import QUANTILE_COLUMNS
from traffic_sim.model_config import ModelConfig, load_model_config
from traffic_sim.quantile_lightgbm import (
    Widenings,
    counted_before,
    feature_matrix,
    labelled_examples,
    volume_from,
    widen,
)
from traffic_sim.raw import BuildError
from traffic_sim.split import load_split, require_examples
from traffic_sim.staging import sql_string

SAVED_CONFIG = "config.yaml"
SAVED_SPLIT = "split.yaml"
SAVED_WIDENINGS = "calibration.yaml"  # issue #50


def save_models(
    models: dict[str, lgb.Booster],
    config_path: Path,
    split: Path,
    model_dir: Path,
    widenings: Widenings | None = None,
) -> list[Path]:
    """Save a full run's refit models to ``model_dir``: one LightGBM text model
    file per quantile (``q10.txt``, ``q50.txt``, ``q90.txt``; each holds its
    feature names and the categories its text features were coded with), with
    byte copies of the Model Config (``config.yaml``) and its split file
    (``split.yaml``), which ``predict`` reads for the target transform and the
    location test intersections, and the band's ``widenings``, if any, in
    ``calibration.yaml`` (issue #50). Returns the files written (issue #37)."""
    model_dir = Path(model_dir)
    model_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, booster in models.items():
        booster.save_model(model_dir / f"{name}.txt")
        written.append(model_dir / f"{name}.txt")
    for source, saved in [(config_path, SAVED_CONFIG), (split, SAVED_SPLIT)]:
        (model_dir / saved).write_bytes(Path(source).read_bytes())
        written.append(model_dir / saved)
    if widenings is not None:
        (model_dir / SAVED_WIDENINGS).write_text(
            yaml.safe_dump(widenings.model_dump()), encoding="utf-8"
        )
        written.append(model_dir / SAVED_WIDENINGS)
    return written


def load_widenings(model_dir: Path, config: ModelConfig) -> Widenings | None:
    """The saved band widenings: none for a model whose Model Config doesn't
    ``calibrate_band``, as every model saved before issue #50. Raises
    BuildError if a calibrated model has no or a bad ``calibration.yaml``."""
    if not config.calibrate_band:
        return None
    path = Path(model_dir) / SAVED_WIDENINGS
    if not path.is_file():
        raise BuildError(f"no band widenings at {path}")
    try:
        return Widenings.model_validate(yaml.safe_load(path.read_text("utf-8")))
    except ValidationError as error:
        raise BuildError(f"{path}: invalid band widenings: {error}") from error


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
    for ``sqrt``) and are sorted per row so q10 <= q50 <= q90; a calibrated
    model's band is then widened by each row's group's saved widening, as the
    refit's was (issue #50). Raises BuildError if the model, its widenings or
    a feature is missing (issue #37)."""
    config = load_saved_config(model_dir)
    split = load_split(config.split)
    require_examples(examples)
    con = duckdb.connect()
    refit_columns, needed = labelled_examples(con, examples, split, config)
    widenings = load_widenings(model_dir, config)
    frame = con.sql(f"""SELECT row_id, never_counted,
            centreline_intersection_id AS intersection,
            years_since_last_count IS NOT NULL AS earlier_count,
            {", ".join(needed)}
        FROM labelled ORDER BY row_id""").df()
    no_fit = pd.Series(False, index=frame.index)
    # text features: recoded to the model file's categories by LightGBM
    x = feature_matrix(frame, config, refit_columns, set(), no_fit, None)
    to_volume = volume_from(config)
    predicted = np.zeros((len(frame), len(QUANTILE_COLUMNS)))
    for i, name in enumerate(QUANTILE_COLUMNS):
        model_file = Path(model_dir) / f"{name}.txt"
        if not model_file.is_file():
            raise BuildError(f"no {name} model at {model_file}")
        predicted[:, i] = to_volume(lgb.Booster(model_file=model_file).predict(x))
    predicted.sort(axis=1)
    if widenings is not None:  # each row's group as the refit saw it
        predicted = widen(predicted, counted_before(frame, set()), widenings)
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
