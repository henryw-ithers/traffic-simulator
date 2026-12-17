"""The Model Config (ADR-0015): one YAML file pinning a Volume Model training
result's model type, features, hyperparameters, quantiles, seed, split file and,
optionally, the examples' source provenance."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from traffic_sim.examples import PANDEMIC_END, PANDEMIC_START
from traffic_sim.raw import BuildError
from traffic_sim.split import DatasetDownload

BAND = [0.1, 0.5, 0.9]  # D7 on #13; evaluate's contract names them q10, q50, q90

NOT_FEATURES = {
    "volume",  # the label
    "count_id",
    "count_date",
    "provenance",
    "split_set",
    "never_counted",
    # Sources of point-in-time features, kept for the leak audit.
    "street_neighbour_id",
    "street_neighbour_count_date",
    # The refit's neighbours, which may be validation intersections (#28);
    # quantile_lightgbm swaps them in for the refit, never in selection.
    "refit_street_neighbour_volume",
    "refit_street_neighbour_km",
    "refit_street_neighbour_id",
    "refit_street_neighbour_count_date",
    "last_volume_count_date",
    "area_trend_source_date",
    "area_trend_neighbour_ids",
    "recent_area_trend_source_date",
    "recent_area_trend_neighbour_ids",
    # Which source filled the lane features (issue #31).
    "lanes_source",
    "parking_source",
}
"""Example columns that are labels, identifiers or split bookkeeping."""


HISTORY_COLUMNS = [
    "years_since_last_count",
    "last_volume",
    "years_since_last_volume",
    # anchored on this intersection's last count (issue #33)
    "area_trend",
    "growth_adjusted_last_volume",
]

SET_BY_CONFIG = {
    "objective",
    "alpha",
    "seed",
    "deterministic",
    "verbosity",
    "num_boost_round",
    "early_stopping_rounds",
    # bagging (``bagging_fraction``, ``bagging_freq``) draws from ``seed``
    "bagging_seed",
}
"""LightGBM parameters train sets itself from the config's other fields.

Any other LightGBM parameter passes through ``hyperparameters``, among them
bagging, ``max_depth``, ``cat_smooth`` and ``min_data_per_group`` (issue #39),
under the config's ``seed`` and ``deterministic``."""


class ModelConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    model: Literal["historical_average", "lightgbm"]
    features: list[str] = []
    # lightgbm only: LightGBM parameters
    hyperparameters: dict[str, int | float | str | bool] = {}
    # lightgbm only: the most boosting rounds, and the early-stopping patience
    # on validation
    num_boost_round: int = Field(default=1000, gt=0)
    early_stopping_rounds: int = Field(default=50, gt=0)
    # lightgbm only: early stopping may not stop before this round (0: no
    # minimum; Henry, 2026-12-11, #36)
    early_stopping_min_rounds: int = Field(default=0, ge=0)
    # lightgbm only: early stopping's minimum improvement, in vehicles of
    # validation MAE; quantile_lightgbm converts it to the pinball-loss units
    # early stopping measures (0: any improvement counts; issue #39)
    early_stopping_min_improvement: float = Field(default=0.0, ge=0)
    # lightgbm only: ``sqrt`` trains every quantile model on the square root of
    # the volume and squares its predictions back (negatives clipped to 0)
    # before any metric, band or prediction file; a quantile of the square
    # root, squared, is the same quantile of the volume (issue #39)
    target_transform: Literal["none", "sqrt"] = "none"
    quantiles: list[float] = BAND
    seed: int
    split: Path
    # the examples' source datasets and download dates; if set, train refuses
    # examples with any other
    provenance: list[DatasetDownload] | None = None
    # historical_average only: pandemic-period counts are not history
    exclude_pandemic_period: bool = False
    # lightgbm only: sample weight of pandemic-period training examples
    pandemic_weight: float = Field(default=1.0, gt=0, le=1)
    # last day of the pandemic period that the two above apply to, from
    # PANDEMIC_START
    pandemic_end: date = PANDEMIC_END
    # lightgbm only: the share of training intersections, drawn with the seed,
    # whose HISTORY_COLUMNS are blanked so the model learns the never-counted
    # case it meets at validation and location test intersections
    history_mask_share: float = Field(default=0.0, ge=0, lt=1)
    # lightgbm only: widen the q10 to q90 band by conformalized quantile
    # regression, one widening per calibration group (counted before, never
    # counted), each set on its validation rows; the widenings themselves are
    # a result of the fit, saved with the model (issue #50)
    calibrate_band: bool = False

    @property
    def sqrt_target(self) -> bool:
        """Whether the models learn the square root of the volume
        (``target_transform`` ``sqrt``)."""
        return self.target_transform == "sqrt"

    @model_validator(mode="after")
    def _check(self) -> ModelConfig:
        if self.pandemic_end < PANDEMIC_START:
            raise ValueError(f"pandemic_end must be on or after {PANDEMIC_START}")
        if self.quantiles != BAND:
            raise ValueError(f"quantiles must be {BAND} (the band, D7 on #13)")
        if leaky := sorted(NOT_FEATURES & set(self.features)):
            raise ValueError(f"features can't include {', '.join(leaky)}")
        if self.model == "historical_average":
            if (
                self.features
                or self.hyperparameters
                or self.pandemic_weight != 1
                or self.history_mask_share
                or self.target_transform != "none"
                or self.calibrate_band
                or {
                    "num_boost_round",
                    "early_stopping_rounds",
                    "early_stopping_min_rounds",
                    "early_stopping_min_improvement",
                }
                & self.model_fields_set
            ):
                raise ValueError(
                    "historical_average takes no features, hyperparameters, "
                    "num_boost_round, early_stopping_rounds, "
                    "early_stopping_min_rounds, early_stopping_min_improvement, "
                    "pandemic_weight, history_mask_share, target_transform or "
                    "calibrate_band "
                    "(its grouping keys are fixed)"
                )
        else:
            if not self.features:
                raise ValueError("lightgbm needs features")
            if reserved := sorted(SET_BY_CONFIG & set(self.hyperparameters)):
                raise ValueError(
                    f"hyperparameters can't set {', '.join(reserved)}; "
                    "train sets them from the config"
                )
            if self.exclude_pandemic_period:
                raise ValueError(
                    "exclude_pandemic_period is historical_average only; "
                    "lightgbm uses pandemic_weight or the pandemic_period feature"
                )
        return self


def load_model_config(path: Path) -> ModelConfig:
    """Read and validate a Model Config; its ``split`` resolves against the
    config file's folder. Raises BuildError naming the file and the problem."""
    path = Path(path)
    if not path.is_file():
        raise BuildError(f"no Model Config at {path}")
    try:
        config = ModelConfig.model_validate(yaml.safe_load(path.read_text("utf-8")))
    except ValidationError as error:
        raise BuildError(f"{path}: invalid Model Config: {error}") from error
    config.split = (path.parent / config.split).resolve()
    return config
