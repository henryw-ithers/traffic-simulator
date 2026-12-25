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
from traffic_sim.examples.street_neighbours import OTHER_LEGS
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
    "ttc_timetable_date",  # issue #46
    "floor_space_snapshot_date",  # issue #44
    "businesses_snapshot_date",
    "bike_facility_known_from",  # issue #47
    "midblock_approach_count_date",  # issue #56
    "midblock_exit_count_date",
    # Which source filled the lane features (issue #31).
    "lanes_source",
    "parking_source",
    # The census the population features came from (issue #45).
    "census_year",
    # The other legs' neighbours' sources and refit copies (issue #57).
    *(
        f"{prefix}{leg}_neighbour_{column}"
        for leg in OTHER_LEGS
        for prefix, columns in (
            ("", ("id", "count_date")),
            ("refit_", ("volume", "km", "id", "count_date")),
        )
        for column in columns
    ),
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
under the config's ``seed`` and ``deterministic``. The learning rate, bagging
and the L1 penalty are also typed fields (``TYPED_PARAMETERS``, issue #49); a
config sets each in one place or the other, not both."""


STOPPING_LEARNING_RATE = 0.1
"""The learning rate the round-based stopping settings are written for: part
2a's. At it, ``stopping_scale`` is 1 and stopping is part 2a's (issue #49)."""

TYPED_PARAMETERS = {
    "learning_rate": {"learning_rate", "shrinkage_rate", "eta"},
    "bagging_fraction": {"bagging_fraction", "sub_row", "subsample", "bagging"},
    "bagging_freq": {"bagging_freq", "subsample_freq"},
    "lambda_l1": {"lambda_l1", "reg_alpha", "l1_regularization"},
}
"""The Model Config's typed LightGBM settings (issue #49), each with the
LightGBM names and aliases ``hyperparameters`` can't also set when it is set.
Configs from before #49 set them, if at all, in ``hyperparameters``."""


class QuantileSettings(BaseModel):
    """One quantile model's own LightGBM settings (ADR-0015 amendment 1). One
    left out is the shared one; ``hyperparameters`` lists only what differs."""

    model_config = ConfigDict(extra="forbid")

    learning_rate: float | None = None
    bagging_fraction: float | None = None
    bagging_freq: int | None = None
    lambda_l1: float | None = None
    hyperparameters: dict[str, int | float | str | bool] = {}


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
    # lightgbm with target_transform ``sqrt`` only: the q10 and q90 models'
    # minimum improvement is the same share of their own error as q50's is of
    # its (quantile_lightgbm.MIN_IMPROVEMENT_SHARES), not q50's own (Henry,
    # 2026-12-18; spec #40, user story 49)
    min_improvement_by_quantile: bool = False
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
    # lightgbm only (issue #49): LightGBM's learning rate. When set here, the
    # round-based stopping settings are scaled by STOPPING_LEARNING_RATE / it
    # (``stopping_scale``). Unset, LightGBM's default (0.1) or a
    # ``hyperparameters`` ``learning_rate`` applies, unscaled, as before #49.
    learning_rate: float | None = Field(default=None, gt=0, le=1)
    # lightgbm only (issue #49): the share of training rows each tree is grown
    # on, drawn afresh every ``bagging_freq`` trees from ``seed``; set both or
    # neither
    bagging_fraction: float | None = Field(default=None, gt=0, le=1)
    bagging_freq: int | None = Field(default=None, ge=1)
    # lightgbm only (issue #49): the L1 penalty on leaf values
    lambda_l1: float | None = Field(default=None, ge=0)
    # lightgbm only (ADR-0015 amendment 1): settings of one quantile's model,
    # over the shared ones above; ``for_quantile`` combines them
    quantile_settings: dict[Literal["q10", "q50", "q90"], QuantileSettings] | None = (
        None
    )

    def for_quantile(self, name: str) -> ModelConfig:
        """The Model Config the ``name`` (``q10``, ``q50`` or ``q90``) model
        trains with: this one with that entry of ``quantile_settings``, if any,
        in place of the shared settings, and no such section. Raises
        ValidationError if the combined settings aren't a valid config."""
        if self.quantile_settings is None:
            return self
        own = self.quantile_settings.get(name, QuantileSettings())
        # shortcut: a hyperparameter is replaced by its own name only; an entry
        # naming a shared one by a LightGBM alias would need the alias resolved
        return ModelConfig.model_validate(
            self.model_dump(exclude={"quantile_settings"})
            | own.model_dump(exclude_none=True)
            | {"hyperparameters": self.hyperparameters | own.hyperparameters}
        )

    @property
    def typed_parameters(self) -> dict[str, int | float]:
        """The typed LightGBM settings this config sets (issue #49)."""
        return {
            name: value
            for name in TYPED_PARAMETERS
            if (value := getattr(self, name)) is not None
        }

    @property
    def stopping_scale(self) -> float:
        """What the round-based stopping settings are multiplied by:
        STOPPING_LEARNING_RATE / ``learning_rate``, or 1 if ``learning_rate``
        isn't set (issue #49). A slower learning rate needs more rounds to
        improve as much, so it gets a longer minimum and patience."""
        if self.learning_rate is None:
            return 1.0
        return STOPPING_LEARNING_RATE / self.learning_rate

    @property
    def scaled_early_stopping_rounds(self) -> int:
        """The patience training uses: ``early_stopping_rounds`` times
        ``stopping_scale``, rounded, at least 1."""
        return max(1, round(self.early_stopping_rounds * self.stopping_scale))

    @property
    def scaled_early_stopping_min_rounds(self) -> int:
        """The minimum rounds training uses: ``early_stopping_min_rounds``
        times ``stopping_scale``, rounded."""
        return round(self.early_stopping_min_rounds * self.stopping_scale)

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
                or self.min_improvement_by_quantile
                or self.typed_parameters
                or self.quantile_settings is not None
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
                    "min_improvement_by_quantile, "
                    "pandemic_weight, history_mask_share, target_transform, "
                    f"calibrate_band, {', '.join(TYPED_PARAMETERS)} "
                    "or quantile_settings "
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
            for name in self.typed_parameters:
                if twice := sorted(TYPED_PARAMETERS[name] & set(self.hyperparameters)):
                    raise ValueError(
                        f"{name} is set, so hyperparameters can't also set "
                        f"{', '.join(twice)}"
                    )
            if self.min_improvement_by_quantile and not self.sqrt_target:
                raise ValueError(
                    "min_improvement_by_quantile needs target_transform sqrt: its "
                    "shares were measured in square-root units"
                )
            if (self.bagging_fraction is None) != (self.bagging_freq is None):
                raise ValueError(
                    "set both bagging_fraction and bagging_freq, or neither"
                )
            if self.exclude_pandemic_period:
                raise ValueError(
                    "exclude_pandemic_period is historical_average only; "
                    "lightgbm uses pandemic_weight or the pandemic_period feature"
                )
            for name in self.quantile_settings or {}:
                try:
                    self.for_quantile(name)
                except ValidationError as error:
                    raise ValueError(f"quantile_settings {name}: {error}") from error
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
