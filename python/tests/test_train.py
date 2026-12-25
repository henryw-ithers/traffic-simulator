"""``traffic-sim train CONFIG`` seam tests (issue #18): Model Config validation,
the baseline through its config, and the LightGBM quantile model on a small
synthetic examples table.

The LightGBM fixture: twelve intersections counted once a year from 2018 to
2025 at 08:00, 12:00 and 17:00 on two approaches and two movements. The split
holds intersections 1 and 2 out as the location test set and 3 as a validation
intersection; 2024 is validation by date and 2025 is the time test set, except
at intersections 11 and 12, outside the Study Area, where it is unused.
"""

import hashlib
from datetime import date
from pathlib import Path

import duckdb
import mlflow
import numpy as np
import pandas as pd
import pytest
import yaml
from pydantic import ValidationError

from traffic_sim.cli import main
from traffic_sim.importance import mae_importance
from traffic_sim.model_config import ModelConfig, load_model_config
from traffic_sim.raw import BuildError
from traffic_sim.search import load_search_settings
from traffic_sim.split import Split
from traffic_sim.train import train

CONFIGS = Path(__file__).resolve().parents[1] / "configs"
FEATURES = [
    "hour", "day_of_week", "month", "year", "is_peak", "approach", "movement",
    "highest_road_class", "lowest_road_class", "leg_count", "road_class_group",
    "signal_system", "control_mode", "longitude", "latitude",
    "years_since_last_count", "layout_history_known", "pandemic_period",
]  # fmt: skip
SPLIT = Split(
    seed=1,
    location_share=0.25,
    cut_off=date(2025, 1, 1),
    validation_share=0.1,
    validation_cut_off=date(2024, 1, 1),
    drawn=date(2026, 12, 4),
    provenance=[],
    location_test_ids=[1, 2],
    validation_ids=[3],
)
PROVENANCE = [{"dataset": "tmc", "download_date": "2026-12-04"}]  # the examples'
# labels a leak could see: location test, time test and unused rows
HELD_OUT = "centreline_intersection_id IN (1, 2) OR count_date >= DATE '2025-01-01'"


def write_config(path: Path, **fields) -> Path:
    config = {
        "name": "lgbm",
        "model": "lightgbm",
        "features": FEATURES,
        "hyperparameters": {
            "num_leaves": 7,
            "min_data_in_leaf": 5,
            "learning_rate": 0.1,
        },
        "num_boost_round": 60,
        "early_stopping_rounds": 10,
        "seed": 7,
        "split": "split.yaml",
        **fields,
    }
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path


def examples_frame() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    classes = ["Major Arterial", "Minor Arterial", "Collector", "Local"]
    rows = []
    for cid in range(1, 13):
        high, low = classes[cid % 2], classes[2 + cid % 2]
        for year in range(2018, 2026):
            day = date(year, 5, 8 + cid % 5)
            for hour in (8, 12, 17):
                for approach in ("N", "E"):
                    for movement in ("thru", "left"):
                        volume = (400 if cid % 2 else 150) * (
                            1.5 if hour != 12 else 1.0
                        ) * (1.0 if movement == "thru" else 0.2) * (
                            0.6 if year in (2020, 2021) else 1.0
                        ) + rng.normal(
                            0, 10
                        )
                        rows.append({
                            "count_id": cid * 100 + year - 2000,
                            "count_date": day,
                            "centreline_intersection_id": cid,
                            "in_study_area": cid <= 10,
                            "hour": hour,
                            "day_of_week": day.isoweekday(),
                            "month": 5,
                            "year": year,
                            "is_peak": hour != 12 and day.isoweekday() <= 5,
                            "approach": approach,
                            "movement": movement,
                            "highest_road_class": high,
                            "lowest_road_class": low,
                            "leg_count": 3 + cid % 2,
                            "road_class_group": "arterial",
                            "is_signalized": cid % 3 != 0,
                            "signal_system": "TransSuite" if cid % 3 else None,
                            "control_mode": "SA1" if cid % 3 else None,
                            "longitude": -79.4 + cid / 100,
                            "latitude": 43.65,
                            "years_since_last_count": None if year == 2018 else 1.0,
                            "layout_history_known": cid % 4 != 0,
                            "pandemic_period": year in (2020, 2021),
                            "last_volume": None if year == 2018 else round(volume),
                            "street_neighbour_volume": round(volume * 0.9),
                            "refit_street_neighbour_volume": round(volume * 0.9),
                            "volume": max(0, round(volume)),
                        })  # fmt: skip
    return pd.DataFrame(rows)


def write_examples(path: Path, held_out_volume: int | None = None) -> Path:
    frame = examples_frame()  # noqa: F841 (read by DuckDB below)
    volume = (
        "volume"
        if held_out_volume is None
        else f"CASE WHEN {HELD_OUT} THEN {held_out_volume} ELSE volume END"
    )
    duckdb.connect().execute(f"""COPY (
        SELECT * REPLACE (CAST({volume} AS BIGINT) AS volume),
            [{{'dataset': 'tmc', 'download_date': DATE '2026-12-04'}}] AS provenance
        FROM frame) TO '{path}' (FORMAT parquet)""")
    return path


@pytest.fixture()
def run_dir(tmp_path: Path) -> Path:
    (tmp_path / "split.yaml").write_text(SPLIT.model_dump_json())  # JSON is YAML
    write_examples(tmp_path / "examples.parquet")
    return tmp_path


def run_lightgbm(run_dir: Path, name: str = "run", **fields) -> pd.DataFrame:
    config = write_config(run_dir / f"{name}.yaml", **fields)
    train(config, run_dir / "examples.parquet", run_dir / name, run_dir / "mlflow")
    return read(run_dir / name / "predictions.parquet")


def read(path: Path) -> pd.DataFrame:
    return duckdb.connect().execute(f"""SELECT * EXCLUDE (provenance) FROM '{path}'
        ORDER BY count_id, hour, approach, movement""").df()


# --- Model Config ---------------------------------------------------------


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"model": "random_forest"}, "model"),
        ({"colour": "red"}, "colour"),
        ({"quantiles": [0.05, 0.5, 0.95]}, "quantiles"),
        ({"features": []}, "features"),
        ({"features": ["hour", "volume"]}, "volume"),
        (
            {"features": ["hour", "refit_street_neighbour_volume"]},
            "refit_street_neighbour_volume",
        ),
        ({"hyperparameters": {"objective": "l2"}}, "objective"),
        ({"hyperparameters": {"num_boost_round": 5}}, "num_boost_round"),
        ({"hyperparameters": {"bagging_seed": 5}}, "bagging_seed"),
        ({"num_boost_round": 0}, "num_boost_round"),
        ({"pandemic_weight": 0}, "pandemic_weight"),
        ({"exclude_pandemic_period": True}, "exclude_pandemic_period"),
        ({"pandemic_end": "2019-12-31"}, "pandemic_end"),
        ({"history_mask_share": 1}, "history_mask_share"),
        ({"target_transform": "log"}, "target_transform"),
        ({"early_stopping_min_improvement": -1}, "early_stopping_min_improvement"),
        ({"model": "historical_average"}, "features"),
    ],
)
def test_a_bad_model_config_is_refused_naming_the_problem(
    tmp_path: Path, fields: dict, message: str
) -> None:
    config = write_config(tmp_path / "bad.yaml", **fields)
    with pytest.raises(BuildError, match=message) as error:
        load_model_config(config)
    assert "bad.yaml" in str(error.value)


def test_cli_reports_a_bad_config_and_exits_1(tmp_path, capsys) -> None:
    config = write_config(tmp_path / "bad.yaml", model="random_forest")
    assert main(["train", str(config)]) == 1
    assert "bad.yaml" in capsys.readouterr().err


def test_the_split_path_is_relative_to_the_config_file(tmp_path: Path) -> None:
    config = load_model_config(write_config(tmp_path / "c.yaml"))
    assert config.split == tmp_path / "split.yaml"
    assert config.quantiles == [0.1, 0.5, 0.9]


@pytest.mark.parametrize("name", ["baseline", "lightgbm"])
def test_committed_configs_are_valid(name: str) -> None:
    config = load_model_config(CONFIGS / f"{name}.yaml")
    assert config.name == name
    assert config.split.is_file()
    assert config.provenance  # pinned to the final runs' examples


def test_boosting_rounds_are_typed_fields_for_lightgbm_only() -> None:
    config = load_model_config(CONFIGS / "lightgbm.yaml")
    assert (config.num_boost_round, config.early_stopping_rounds) == (8000, 100)
    for ablation in (CONFIGS / "ablation").glob("*.yaml"):
        assert load_model_config(ablation).num_boost_round in (
            3000, 6000, 8000, 30000,
        )  # fmt: skip
    with pytest.raises(ValidationError, match="early_stopping_rounds"):
        ModelConfig(
            name="b", model="historical_average", seed=0, split="s.yaml",
            early_stopping_rounds=10,
        )  # fmt: skip
    for field in ({"target_transform": "sqrt"}, {"early_stopping_min_improvement": 1}):
        with pytest.raises(ValidationError, match=next(iter(field))):
            ModelConfig(
                name="b", model="historical_average", seed=0, split="s.yaml",
                **field,
            )  # fmt: skip


@pytest.mark.parametrize("transform, learns_sqrt", [("none", False), ("sqrt", True)])
def test_the_config_says_whether_models_learn_the_square_root(
    tmp_path: Path, transform: str, learns_sqrt: bool
) -> None:
    config = write_config(tmp_path / "c.yaml", target_transform=transform)
    assert load_model_config(config).sqrt_target is learns_sqrt
    assert load_model_config(write_config(tmp_path / "d.yaml")).sqrt_target is False


# --- LightGBM -------------------------------------------------------------


def run_rounds(run_dir: Path, name: str, **fields) -> tuple[pd.DataFrame, dict]:
    config = write_config(run_dir / f"{name}.yaml", **fields)
    run_id = train(
        config, run_dir / "examples.parquet", run_dir / name, run_dir / "mlflow",
        q50_only=True,
    )  # fmt: skip
    preds = read(run_dir / name / "predictions.parquet")
    return preds, mlflow.get_run(run_id).data.params


def test_a_minimum_below_the_plain_early_stop_changes_nothing(run_dir: Path) -> None:
    plain, plain_params = run_rounds(run_dir, "plain")
    # patience 10, so plain early stopping can't stop before round 10
    assert int(plain_params["rounds_trained_q50"]) >= 10
    floored, params = run_rounds(run_dir, "floored", early_stopping_min_rounds=5)
    pd.testing.assert_frame_equal(plain, floored)
    for key in ("best_iteration_q50", "rounds_trained_q50"):
        assert params[key] == plain_params[key]
    assert params["hp_early_stopping_min_rounds"] == "5"
    assert plain_params["hp_early_stopping_min_rounds"] == "0"


def test_early_stopping_never_stops_before_the_minimum(run_dir: Path) -> None:
    fields = {"early_stopping_rounds": 1, "num_boost_round": 60,
              "hyperparameters": {"num_leaves": 7, "min_data_in_leaf": 5,
                                  "learning_rate": 0.5}}  # fmt: skip
    _, plain = run_rounds(run_dir, "plain", **fields)
    assert int(plain["rounds_trained_q50"]) < 40  # plain stopping ends early
    _, floored = run_rounds(run_dir, "floored", early_stopping_min_rounds=40, **fields)
    assert int(floored["rounds_trained_q50"]) >= 40
    assert int(floored["best_iteration_q50"]) <= int(floored["rounds_trained_q50"])


def test_predicts_every_validation_and_test_row_in_order(run_dir: Path) -> None:
    got = run_lightgbm(run_dir)
    sets = got.groupby("test_set").size().to_dict()
    # validation: intersection 3 before 2025 (7 counts) and 2024 at the 9 others
    # outside the location test set; time test: 2025 at intersections 3 to 10
    assert sets == {
        "validation": (7 + 9) * 12,
        "location_test": 2 * 8 * 12,
        "time_test": 8 * 12,
    }
    assert set(got["model"]) == {"lgbm"}
    assert got[["q10", "q50", "q90"]].notna().all().all()
    assert ((got.q10 <= got.q50) & (got.q50 <= got.q90)).all()
    assert main(["evaluate", str(run_dir / "run" / "predictions.parquet")]) == 0


def test_two_runs_with_the_same_config_and_seed_are_identical(run_dir: Path) -> None:
    pd.testing.assert_frame_equal(
        run_lightgbm(run_dir, "a"), run_lightgbm(run_dir, "b")
    )


@pytest.mark.parametrize("target_transform", ["none", "sqrt"])
def test_no_held_out_or_post_cut_off_label_reaches_training(
    run_dir: Path, target_transform: str
) -> None:
    # Same features, wildly different held-out labels: predictions must not move.
    write_examples(run_dir / "examples.parquet", held_out_volume=0)
    zeros = run_lightgbm(run_dir, "zeros", target_transform=target_transform)
    write_examples(run_dir / "examples.parquet", held_out_volume=100_000)
    huge = run_lightgbm(run_dir, "huge", target_transform=target_transform)
    pd.testing.assert_frame_equal(
        zeros[["q10", "q50", "q90"]], huge[["q10", "q50", "q90"]]
    )


def test_pandemic_weight_changes_the_model(run_dir: Path) -> None:
    plain = run_lightgbm(run_dir, "plain", features=FEATURES[:-1])
    weighted = run_lightgbm(
        run_dir, "weighted", features=FEATURES[:-1], pandemic_weight=0.1
    )
    assert not plain["q50"].equals(weighted["q50"])


def test_pandemic_end_moves_the_weighted_window(run_dir: Path) -> None:
    default = run_lightgbm(
        run_dir, "default", features=FEATURES[:-1], pandemic_weight=0.1
    )
    longer = run_lightgbm(
        run_dir, "longer", features=FEATURES[:-1], pandemic_weight=0.1,
        pandemic_end="2023-12-31",
    )  # fmt: skip
    assert not default["q50"].equals(longer["q50"])


LAG_FEATURES = [*FEATURES[:-1], "last_volume"]


def change_last_volume(
    run_dir: Path, where: str, value: str, column: str = "last_volume"
) -> None:
    duckdb.connect().execute(f"""COPY (
        SELECT * REPLACE (CASE WHEN {where} THEN {value}
            ELSE {column} END AS {column})
        FROM '{run_dir / "examples.parquet"}') TO '{run_dir / "changed.parquet"}'
        (FORMAT parquet)""")
    (run_dir / "changed.parquet").replace(run_dir / "examples.parquet")


def test_selection_blanks_history_at_validation_intersections(run_dir: Path) -> None:
    before = run_lightgbm(run_dir, "before", features=LAG_FEATURES)
    # Intersection 3 is a validation intersection: in selection its history
    # can't matter (the refit learns from it, so test rows may move).
    change_last_volume(run_dir, "centreline_intersection_id = 3", "0")
    after = run_lightgbm(run_dir, "after", features=LAG_FEATURES)
    valid = before.test_set == "validation"
    pd.testing.assert_frame_equal(
        before[valid].drop(columns="last_volume"),
        after[valid].drop(columns="last_volume"),
    )


def test_time_test_rows_at_validation_intersections_keep_history(
    run_dir: Path,
) -> None:
    before = run_lightgbm(run_dir, "before", features=LAG_FEATURES)
    # Only intersection 3's time test rows change, so no fit does.
    at_3 = "centreline_intersection_id = 3 AND count_date >= DATE '2025-01-01'"
    change_last_volume(run_dir, at_3, "NULL")
    after = run_lightgbm(run_dir, "after", features=LAG_FEATURES)
    rows = (before.centreline_intersection_id == 3) & (before.test_set == "time_test")
    assert rows.any()
    assert not np.allclose(before.q50[rows], after.q50[rows])
    pd.testing.assert_frame_equal(
        before[~rows].drop(columns="last_volume"),
        after[~rows].drop(columns="last_volume"),
    )


def test_the_refit_reads_neighbours_at_validation_intersections_selection_doesnt(
    run_dir: Path,
) -> None:
    features = [*FEATURES, "street_neighbour_volume"]
    before = run_lightgbm(run_dir, "before", features=features)
    # A time test row whose nearest neighbour is a validation intersection: only
    # the refit's column has it (#28).
    at_3 = "centreline_intersection_id = 3 AND count_date >= DATE '2025-01-01'"
    change_last_volume(run_dir, at_3, "0", "refit_street_neighbour_volume")
    after = run_lightgbm(run_dir, "after", features=features)
    rows = (before.centreline_intersection_id == 3) & (before.test_set == "time_test")
    assert rows.any()
    assert not np.allclose(before.q50[rows], after.q50[rows])
    # Selection never reads the refit's column.
    change_last_volume(run_dir, "true", "0", "refit_street_neighbour_volume")
    valid = before.test_set == "validation"
    pd.testing.assert_frame_equal(
        before[valid].drop(columns="refit_street_neighbour_volume"),
        run_lightgbm(run_dir, "all", features=features)[valid].drop(
            columns="refit_street_neighbour_volume"
        ),
    )


def test_history_is_blank_at_location_test_intersections(run_dir: Path) -> None:
    before = run_lightgbm(run_dir, "before", features=LAG_FEATURES)
    change_last_volume(run_dir, "centreline_intersection_id IN (1, 2)", "0")
    pd.testing.assert_frame_equal(
        before.drop(columns="last_volume"),
        run_lightgbm(run_dir, "after", features=LAG_FEATURES).drop(
            columns="last_volume"
        ),
    )


def test_history_mask_covers_years_since_last_count(run_dir: Path) -> None:
    plain = run_lightgbm(run_dir, "plain", features=FEATURES[:-1])
    masked = run_lightgbm(run_dir, "masked", features=FEATURES[:-1],
                          history_mask_share=0.5)  # fmt: skip
    assert not plain["q50"].equals(masked["q50"])


def test_history_mask_blanks_whole_training_intersections(run_dir: Path) -> None:
    features = [*FEATURES[:-1], "last_volume"]
    plain = run_lightgbm(run_dir, "plain", features=features)
    masked = run_lightgbm(run_dir, "masked", features=features,
                          history_mask_share=0.5)  # fmt: skip
    again = run_lightgbm(run_dir, "again", features=features,
                         history_mask_share=0.5)  # fmt: skip
    assert not plain["q50"].equals(masked["q50"])
    pd.testing.assert_frame_equal(masked, again)  # the draw is seeded


def test_run_is_logged_to_mlflow_with_config_metrics_predictions_importance(
    run_dir: Path,
) -> None:
    config = write_config(run_dir / "logged.yaml", provenance=PROVENANCE)
    run_id = train(
        config, run_dir / "examples.parquet", run_dir / "out", run_dir / "mlflow"
    )
    importance = pd.read_parquet(run_dir / "out" / "importance.parquet")
    assert sorted(importance["feature"]) == sorted(FEATURES)
    for table in ("importance", "metrics"):
        sources = duckdb.sql(f"""SELECT DISTINCT provenance
            FROM '{run_dir / "out" / table}.parquet'""").fetchall()
        assert sources == [([{"dataset": "tmc", "download_date": date(2026, 12, 4)}],)]
    run = mlflow.get_run(run_id)
    assert run.data.params["provenance"] == "tmc 2026-12-04"
    assert run.data.tags["config_sha256"] == (
        hashlib.sha256(config.read_bytes()).hexdigest()
    )
    assert "validation_mae" in run.data.metrics
    assert "location_test_mae" in run.data.metrics
    logged = {a.path for a in mlflow.MlflowClient().list_artifacts(run_id)}
    assert {
        "logged.yaml",
        "predictions.parquet",
        "metrics.parquet",
        "importance.parquet",
    } <= logged


def test_examples_from_other_sources_than_the_pinned_ones_are_refused(
    run_dir: Path,
) -> None:
    config = write_config(
        run_dir / "pinned.yaml",
        provenance=[{"dataset": "tmc", "download_date": "2026-11-01"}],
    )
    with pytest.raises(BuildError, match="pinned.yaml pins provenance"):
        train(config, run_dir / "examples.parquet", run_dir / "out", run_dir / "ml")
    assert not (run_dir / "out").exists()


def test_q50_only_scores_validation_alone_and_logs_its_mae(run_dir: Path) -> None:
    config = write_config(run_dir / "q50.yaml")
    run_id = train(
        config, run_dir / "examples.parquet", run_dir / "q50", run_dir / "mlflow",
        q50_only=True,
    )  # fmt: skip
    preds = read(run_dir / "q50" / "predictions.parquet")
    assert set(preds.test_set) == {"validation"}
    assert (preds.q10 == preds.q50).all() and (preds.q90 == preds.q50).all()
    full = run_lightgbm(run_dir, "full")
    full = full[full.test_set == "validation"].reset_index(drop=True)
    # The same q50 model as a full run, whose q50 column differs only where its
    # sort (q10 <= q50 <= q90) swapped in a crossed quantile.
    assert np.isclose(preds.q50, full.q50).mean() > 0.8
    run = mlflow.get_run(run_id)
    assert run.data.tags["q50_only"] == "true"
    halves = [f"validation{half}_{name}" for half in ("", "_unseen", "_next_year")
              for name in ("n", "mae", "geh_under_5_share")]  # fmt: skip
    assert set(run.data.metrics) == {*halves, "training_seconds"}
    # Unseen: intersection 3, 2018 to 2024; next year: 2024 at the nine others
    # (11 and 12 too: validation is citywide). 12 rows per count.
    assert run.data.metrics["validation_unseen_n"] == 7 * 12
    assert run.data.metrics["validation_next_year_n"] == 9 * 12
    unseen = preds.centreline_intersection_id == 3
    error = (preds.q50 - preds.volume).abs()
    assert np.isclose(run.data.metrics["validation_unseen_mae"], error[unseen].mean())
    assert np.isclose(
        run.data.metrics["validation_next_year_mae"], error[~unseen].mean()
    )
    m, c = preds.q50.clip(lower=0), preds.volume
    geh_ok = (np.sqrt(2 * (m - c) ** 2 / (m + c)) < 5)[~unseen]
    assert np.isclose(
        run.data.metrics["validation_next_year_geh_under_5_share"], geh_ok.mean()
    )


# --- Confirmation Set (issue #27) ------------------------------------------

AT_CONFIRMATION = "centreline_intersection_id = 4 AND count_date < DATE '2025-01-01'"


def set_confirmation_volume(run_dir: Path, value: int) -> None:
    duckdb.connect().execute(f"""COPY (
        SELECT * REPLACE (CASE WHEN {AT_CONFIRMATION} THEN {value}
            ELSE volume END AS volume)
        FROM '{run_dir / "examples.parquet"}') TO '{run_dir / "changed.parquet"}'
        (FORMAT parquet)""")
    (run_dir / "changed.parquet").replace(run_dir / "examples.parquet")


@pytest.mark.parametrize("q50_only", [False, True])
def test_no_confirmation_set_row_reaches_any_fit_or_early_stopping(
    run_dir: Path, q50_only: bool
) -> None:
    drawn = SPLIT.model_copy(
        update={"confirmation": {"seed": 5, "share": 0.1,
                                 "drawn": date(2026, 12, 8), "ids": [4]}}
    )  # fmt: skip
    (run_dir / "split.yaml").write_text(drawn.model_dump_json())
    config = write_config(run_dir / "c.yaml")
    runs = []
    for value in (0, 100_000):
        set_confirmation_volume(run_dir, value)
        out = run_dir / str(value)
        train(config, run_dir / "examples.parquet", out, run_dir / "mlflow", q50_only)
        runs.append(read(out / "predictions.parquet"))
    zeros, huge = runs
    assert "confirmation" not in set(zeros.test_set)
    at_4 = zeros.centreline_intersection_id == 4
    # only intersection 4's time test rows are predicted there (full run)
    assert set(zeros.test_set[at_4]) == (set() if q50_only else {"time_test"})
    pd.testing.assert_frame_equal(
        zeros[["q10", "q50", "q90"]], huge[["q10", "q50", "q90"]]
    )


def with_confirmation_set(run_dir: Path) -> None:
    drawn = SPLIT.model_copy(
        update={"confirmation": {"seed": 5, "share": 0.1,
                                 "drawn": date(2026, 12, 8), "ids": [4]}}
    )  # fmt: skip
    (run_dir / "split.yaml").write_text(drawn.model_dump_json())


def test_confirm_scores_the_confirmation_set_with_the_selection_model(
    run_dir: Path,
) -> None:
    with_confirmation_set(run_dir)
    config = write_config(run_dir / "c.yaml", features=LAG_FEATURES)
    examples, mlflow_dir = run_dir / "examples.parquet", run_dir / "mlflow"
    plain = train(config, examples, run_dir / "plain", mlflow_dir, q50_only=True)
    confirmed = train(
        config, examples, run_dir / "confirmed", mlflow_dir, q50_only=True,
        confirm=True,
    )  # fmt: skip
    preds = read(run_dir / "confirmed" / "predictions.parquet")
    rows = preds.test_set == "confirmation"
    # Intersection 4 before the cut-off: 2018 to 2024, 12 rows per count.
    assert set(preds.centreline_intersection_id[rows]) == {4}
    assert rows.sum() == 7 * 12
    # Validation is scored as without --confirm.
    pd.testing.assert_frame_equal(
        read(run_dir / "plain" / "predictions.parquet"),
        preds[~rows].reset_index(drop=True),
    )
    metrics = mlflow.get_run(confirmed).data.metrics
    assert {k: v for k, v in metrics.items() if not k.startswith("confirmation")
            and k != "training_seconds"} == {
        k: v for k, v in mlflow.get_run(plain).data.metrics.items()
        if k != "training_seconds"
    }  # fmt: skip
    error = (preds.q50 - preds.volume).abs()[rows]
    assert metrics["confirmation_n"] == 7 * 12
    assert np.isclose(metrics["confirmation_mae"], error.mean())
    assert "confirmation_geh_under_5_share" in metrics


def confirm_run(run_dir: Path, name: str) -> pd.DataFrame:
    config = write_config(run_dir / "c.yaml", features=LAG_FEATURES)
    train(config, run_dir / "examples.parquet", run_dir / name, run_dir / "mlflow",
          q50_only=True, confirm=True)  # fmt: skip
    return read(run_dir / name / "predictions.parquet")


def test_confirmation_set_rows_look_never_counted(run_dir: Path) -> None:
    with_confirmation_set(run_dir)
    before = confirm_run(run_dir, "before")
    change_last_volume(run_dir, "centreline_intersection_id = 4", "0")
    after = confirm_run(run_dir, "after")
    pd.testing.assert_frame_equal(
        before.drop(columns="last_volume"), after.drop(columns="last_volume")
    )


def test_confirm_keeps_confirmation_set_labels_out_of_every_fit(
    run_dir: Path,
) -> None:
    with_confirmation_set(run_dir)
    set_confirmation_volume(run_dir, 0)
    zeros = confirm_run(run_dir, "zeros")
    set_confirmation_volume(run_dir, 100_000)
    huge = confirm_run(run_dir, "huge")
    assert (zeros.test_set == "confirmation").any()
    pd.testing.assert_frame_equal(zeros[["q50"]], huge[["q50"]])


@pytest.mark.parametrize("q50_only", [False, True])
def test_confirm_is_refused_without_a_confirmation_set(
    run_dir: Path, q50_only: bool
) -> None:
    config = write_config(run_dir / "c.yaml")
    with pytest.raises(BuildError, match="--confirm"):
        train(config, run_dir / "examples.parquet", run_dir / "out",
              run_dir / "mlflow", q50_only=q50_only, confirm=True)  # fmt: skip


def test_cli_confirm_flag(run_dir: Path, capsys) -> None:
    with_confirmation_set(run_dir)
    config = write_config(run_dir / "c.yaml")
    assert main(["train", str(config), "--examples", str(run_dir / "examples.parquet"),
                 "--out-dir", str(run_dir / "cli"), "--mlflow-dir",
                 str(run_dir / "mlflow"), "--q50-only", "--confirm"]) == 0  # fmt: skip
    preds = read(run_dir / "cli" / "predictions.parquet")
    assert (preds.test_set == "confirmation").any()


class _UsesOnlyA:
    """A fitted model stand-in whose predictions read column ``a`` alone."""

    def fit(self, x, y):  # scikit-learn's estimator checks look for it
        return self

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        return np.asarray(x["a"], dtype=float)


def test_importance_of_an_unused_feature_is_zero_when_rows_are_sampled() -> None:
    rng = np.random.default_rng(1)
    x = pd.DataFrame({"a": rng.normal(size=400), "b": rng.normal(size=400)})
    y = x["a"].to_numpy() + rng.normal(size=400)
    importance = mae_importance(_UsesOnlyA(), x, y, ["a", "b"], seed=7, rows=50)
    by_feature = importance.set_index("feature")
    assert by_feature.loc["b", "mae_increase_mean"] == 0.0
    assert by_feature.loc["a", "mae_increase_mean"] > 0.0


# --- Stopping rule and square-root target (issue #39) -----------------------


def curve_of(run_dir: Path, name: str) -> pd.DataFrame:
    return pd.read_parquet(run_dir / name / "validation_curve.parquet")


def test_the_q50_validation_curve_is_saved_one_row_per_round(run_dir: Path) -> None:
    config = write_config(run_dir / "curve.yaml")
    run_id = train(
        config, run_dir / "examples.parquet", run_dir / "curve", run_dir / "mlflow",
        q50_only=True,
    )  # fmt: skip
    preds = read(run_dir / "curve" / "predictions.parquet")
    params = mlflow.get_run(run_id).data.params
    curve = curve_of(run_dir, "curve")
    rounds = int(params["rounds_trained_q50"])
    assert list(curve["round"]) == list(range(1, rounds + 1))
    assert curve.provenance.notna().all()
    # q50's pinball loss is half the absolute error, so at the best round (the
    # model the predictions come from) it is half the validation MAE.
    best = int(params["best_iteration_q50"])
    loss = curve.set_index("round").validation_pinball_loss
    assert np.isclose(2 * loss[best], (preds.q50 - preds.volume).abs().mean())
    logged = {a.path for a in mlflow.MlflowClient().list_artifacts(run_id)}
    assert "validation_curve.parquet" in logged


def test_a_huge_minimum_improvement_keeps_round_one_as_the_best(
    run_dir: Path,
) -> None:
    # No later round beats round 1 by 1,000 vehicles of MAE, so early stopping
    # ends the fit after round 1 plus the patience (10).
    _, params = run_rounds(run_dir, "huge", early_stopping_min_improvement=1000)
    assert (params["best_iteration_q50"], params["rounds_trained_q50"]) == ("1", "11")
    assert params["hp_early_stopping_min_improvement"] == "1000.0"


def test_the_minimum_improvement_is_in_vehicles_of_validation_mae(
    run_dir: Path,
) -> None:
    fields = {"early_stopping_rounds": 5, "num_boost_round": 400}
    _, plain = run_rounds(run_dir, "plain", **fields)
    _, params = run_rounds(run_dir, "floor", early_stopping_min_improvement=2, **fields)
    # q50's pinball loss is half the MAE: 2 vehicles of MAE is 1 of loss.
    assert float(params["early_stopping_min_delta"]) == 1.0
    assert int(params["rounds_trained_q50"]) < int(plain["rounds_trained_q50"])
    mae = 2 * curve_of(run_dir, "floor").validation_pinball_loss.to_numpy()
    best = int(params["best_iteration_q50"])
    # The fit stopped because the patience's rounds after the best brought
    # less than 2 vehicles of MAE.
    assert len(mae) == best + 5
    assert mae[best:].min() >= mae[best - 1] - 2


def test_sqrt_predictions_are_squared_back_to_vehicles_and_ordered(
    run_dir: Path,
) -> None:
    plain = run_lightgbm(run_dir, "plain")
    rooted = run_lightgbm(run_dir, "rooted", target_transform="sqrt")
    quantiles = rooted[["q10", "q50", "q90"]]
    assert (quantiles >= 0).all().all()
    assert ((rooted.q10 <= rooted.q50) & (rooted.q50 <= rooted.q90)).all()
    assert not np.allclose(plain.q50, rooted.q50)
    # In vehicles, not square-root units: the fixture's volumes are 20 to 600
    # vehicles (square roots 4 to 25), and both models' MAE is about 12.
    plain_mae = (plain.q50 - plain.volume).abs().mean()
    rooted_mae = (rooted.q50 - rooted.volume).abs().mean()
    assert rooted_mae < 2 * plain_mae
    assert main(["evaluate", str(run_dir / "rooted" / "predictions.parquet")]) == 0


def test_sqrt_q50_is_the_square_of_the_model_s_prediction(run_dir: Path) -> None:
    preds, params = run_rounds(run_dir, "rooted", target_transform="sqrt")
    loss = curve_of(run_dir, "rooted").set_index("round").validation_pinball_loss
    best = int(params["best_iteration_q50"])
    # The curve is in square-root units: half the mean absolute error between
    # the square roots of the volume and of q50.
    error = (np.sqrt(preds.q50) - np.sqrt(preds.volume)).abs().mean()
    assert np.isclose(2 * loss[best], error)
    assert params["hp_target_transform"] == "sqrt"


def test_sqrt_minimum_improvement_is_converted_with_the_validation_volumes(
    run_dir: Path,
) -> None:
    preds, params = run_rounds(
        run_dir, "rooted", target_transform="sqrt", early_stopping_min_improvement=2
    )
    # To first order, a change of d in mean |sqrt(m) - sqrt(c)| is a change of
    # 2 * mean(sqrt(c)) * d in MAE; pinball loss is half of either. Every
    # fixture weight is 1, so the weighted mean is the plain one.
    root_mean = np.sqrt(preds.volume).mean()
    assert np.isclose(float(params["early_stopping_min_delta"]), 2 / 4 / root_mean)


def test_sqrt_permutation_importance_is_in_vehicles(run_dir: Path) -> None:
    run_lightgbm(run_dir, "plain")
    run_lightgbm(run_dir, "rooted", target_transform="sqrt")
    top = [
        pd.read_parquet(run_dir / name / "importance.parquet").mae_increase_mean.max()
        for name in ("plain", "rooted")
    ]
    # In square-root units the top increase would be about 20 times smaller.
    assert top[1] > top[0] / 4


PASS_THROUGH = {"bagging_fraction": 0.5, "bagging_freq": 1, "max_depth": 2,
                "cat_smooth": 5.0, "min_data_per_group": 20}  # fmt: skip


def test_bagging_depth_and_categorical_settings_reach_lightgbm_and_are_logged(
    run_dir: Path,
) -> None:
    base = {"num_leaves": 7, "min_data_in_leaf": 5, "learning_rate": 0.1}
    plain, _ = run_rounds(run_dir, "plain", hyperparameters=base)
    for setting in (["bagging_fraction", "bagging_freq"], ["max_depth"]):
        changed, params = run_rounds(
            run_dir, setting[0],
            hyperparameters=base | {k: PASS_THROUGH[k] for k in setting},
        )  # fmt: skip
        assert not np.allclose(plain.q50, changed.q50), setting
        for key in setting:
            assert params[f"hp_{key}"] == str(PASS_THROUGH[key])
    # Bagging draws its rows from the Model Config's seed: reruns match.
    every, params = run_rounds(run_dir, "all", hyperparameters=base | PASS_THROUGH)
    again, _ = run_rounds(run_dir, "again", hyperparameters=base | PASS_THROUGH)
    pd.testing.assert_frame_equal(every, again)
    assert {f"hp_{key}" for key in PASS_THROUGH} <= set(params)


def test_the_new_fields_defaults_leave_a_run_as_before(run_dir: Path) -> None:
    before, before_params = run_rounds(run_dir, "before")
    stated, params = run_rounds(
        run_dir, "stated", early_stopping_min_improvement=0, target_transform="none"
    )
    pd.testing.assert_frame_equal(before, stated)
    for key in ("best_iteration_q50", "rounds_trained_q50"):
        assert params[key] == before_params[key]
    assert before_params["early_stopping_min_delta"] == "0.0"
    assert before_params["hp_target_transform"] == "none"


def test_the_issue_39_run_configs_differ_from_the_kept_set_only_in_stopping() -> None:
    kept = load_model_config(CONFIGS / "ablation" / "lightgbm_part2a_kept.yaml")
    for name, transform in (("min_improvement", "none"), ("sqrt", "sqrt")):
        config = load_model_config(
            CONFIGS / "ablation" / f"lightgbm_part2a_kept_{name}.yaml"
        )
        assert config.name == f"lightgbm_part2a_kept_{name}"
        assert (
            config.num_boost_round, config.early_stopping_rounds,
            config.early_stopping_min_rounds,
            config.early_stopping_min_improvement, config.target_transform,
        ) == (30000, 500, 2000, 0.05, transform)  # fmt: skip
        changed = {"name", "num_boost_round", "early_stopping_min_improvement",
                   "target_transform"}  # fmt: skip
        assert config.model_dump(exclude=changed) == kept.model_dump(exclude=changed)


# --- Saved model and predict (issue #37) ----------------------------------

KEYS = ["count_id", "hour", "approach", "movement"]


def predict_saved(run_dir: Path, name: str) -> pd.DataFrame:
    out = run_dir / f"{name}_predicted.parquet"
    model_dir = run_dir / name / "model"
    args = ["predict", str(model_dir), "--examples", str(run_dir / "examples.parquet")]
    assert main([*args, "--out", str(out)]) == 0
    return read(out)


@pytest.mark.parametrize("target_transform", ["none", "sqrt"])
def test_predict_from_the_saved_model_reproduces_the_run_s_test_predictions(
    run_dir: Path, target_transform: str
) -> None:
    trained = run_lightgbm(run_dir, "full", target_transform=target_transform)
    predicted = predict_saved(run_dir, "full")
    # every examples row is predicted, test rows exactly as the refit did
    assert len(predicted) == len(examples_frame())
    tests = trained[trained.test_set.isin(["location_test", "time_test"])]
    both = tests.merge(predicted, on=KEYS, suffixes=("", "_saved"))
    assert len(both) == len(tests)
    for q in ("q10", "q50", "q90"):
        np.testing.assert_allclose(both[f"{q}_saved"], both[q], rtol=1e-12)
    assert ((predicted.q10 <= predicted.q50) & (predicted.q50 <= predicted.q90)).all()
    if target_transform == "sqrt":  # squared back from clipped square roots
        assert (predicted[["q10", "q50", "q90"]] >= 0).all().all()


def test_a_full_run_logs_its_saved_model_to_mlflow(run_dir: Path) -> None:
    config = write_config(run_dir / "saved.yaml")
    run_id = train(
        config, run_dir / "examples.parquet", run_dir / "out", run_dir / "mlflow"
    )
    logged = {a.path for a in mlflow.MlflowClient().list_artifacts(run_id, "model")}
    files = ["q10.txt", "q50.txt", "q90.txt", "config.yaml", "split.yaml"]
    assert logged == {f"model/{name}" for name in files}
    # the saved config is the run's, byte for byte
    assert (run_dir / "out" / "model" / "config.yaml").read_bytes() == (
        config.read_bytes()
    )


def test_a_model_saved_without_calibration_predicts_its_raw_band(
    run_dir: Path,
) -> None:
    # Models saved before issue #50 have no widenings: predict leaves them be.
    trained = run_lightgbm(run_dir, "plain", target_transform="sqrt")
    assert not (run_dir / "plain" / "model" / "calibration.yaml").exists()
    predicted = predict_saved(run_dir, "plain")
    tests = trained[trained.test_set.isin(["location_test", "time_test"])]
    both = tests.merge(predicted, on=KEYS, suffixes=("", "_saved"))
    for q in ("q10", "q90"):
        np.testing.assert_allclose(both[f"{q}_saved"], both[q], rtol=1e-12)


# --- Band calibration (issue #50) -------------------------------------------

CALIBRATED = {"target_transform": "sqrt", "calibrate_band": True}
GROUPS = {True: "counted_before", False: "never_counted"}


def widening(band: pd.DataFrame) -> float:
    """The conformal widening, in square roots, that brings ``band`` (one
    group's validation rows) to 80%: the ceil((n + 1) * 0.8)-th smallest of
    each row's distance outside its band."""
    root = np.sqrt(band.volume)
    score = np.maximum(np.sqrt(band.q10) - root, root - np.sqrt(band.q90))
    k = int(np.ceil((len(band) + 1) * 0.8))
    return float(np.sort(score)[k - 1])


def widened(raw: pd.DataFrame, by_group: dict[bool, float]) -> pd.DataFrame:
    """``raw``'s band widened in square roots by its rows' group's widening."""
    w = raw.counted_before.map(by_group)
    low = np.square(np.clip(np.sqrt(raw.q10) - w, 0, None))
    high = np.square(np.clip(np.sqrt(raw.q90) + w, 0, None))
    return pd.DataFrame(
        {"q10": np.minimum(low, raw.q50), "q50": raw.q50,
         "q90": np.maximum(high, raw.q50)}  # fmt: skip
    )


def calibrated_run(run_dir: Path, name: str, **fields) -> tuple[pd.DataFrame, str]:
    config = write_config(run_dir / f"{name}.yaml", **CALIBRATED, **fields)
    run_id = train(config, run_dir / "examples.parquet", run_dir / name,
                   run_dir / "mlflow")  # fmt: skip
    return read(run_dir / name / "predictions.parquet"), run_id


def test_the_calibration_group_is_whether_the_model_saw_an_earlier_count(
    run_dir: Path,
) -> None:
    preds, _ = calibrated_run(run_dir, "cal")
    group = preds.groupby(["test_set", "counted_before"]).size().to_dict()
    # validation: intersection 3 looks unseen (7 counts); 2024 at the nine others
    # was counted in 2023. Location test: never counted. Time test: 2025 at
    # 3 to 10, counted in 2024.
    assert group == {
        ("validation", False): 7 * 12,
        ("validation", True): 9 * 12,
        ("location_test", False): 2 * 8 * 12,
        ("time_test", True): 8 * 12,
    }


def test_two_widenings_come_from_each_group_s_validation_rows(run_dir: Path) -> None:
    raw = run_lightgbm(run_dir, "raw", target_transform="sqrt")
    preds, run_id = calibrated_run(run_dir, "cal")
    raw["counted_before"] = preds.counted_before
    valid = raw[raw.test_set == "validation"]
    expected = {
        counted: widening(valid[valid.counted_before == counted]) for counted in GROUPS
    }
    params = mlflow.get_run(run_id).data.params
    for counted, name in GROUPS.items():
        assert np.isclose(float(params[f"widening_{name}"]), expected[counted])
    # the models are the same; only the band moves, by its group's widening
    pd.testing.assert_series_equal(preds.q50, raw.q50)
    pd.testing.assert_frame_equal(
        preds[["q10", "q50", "q90"]], widened(raw, expected), rtol=1e-12
    )
    # each group's validation rows are now about 80% inside the band: at least
    # the k = ceil((n + 1) * 0.8) rows whose scores are within the widening,
    # the k-th on the band's edge
    metrics = mlflow.get_run(run_id).data.metrics
    for counted, name in GROUPS.items():
        n = (valid.counted_before == counted).sum()
        k = int(np.ceil((n + 1) * 0.8))
        assert k / n <= metrics[f"validation_band_coverage_{name}"] <= 0.9


def test_the_refit_s_test_bands_take_the_widenings_unchanged(run_dir: Path) -> None:
    raw = run_lightgbm(run_dir, "raw", target_transform="sqrt")
    preds, run_id = calibrated_run(run_dir, "cal")
    raw["counted_before"] = preds.counted_before
    params = mlflow.get_run(run_id).data.params
    by_group = {c: float(params[f"widening_{n}"]) for c, n in GROUPS.items()}
    tests = preds.test_set.isin(["location_test", "time_test"])
    pd.testing.assert_frame_equal(
        preds.loc[tests, ["q10", "q50", "q90"]],
        widened(raw[tests], by_group),
        rtol=1e-12,
    )
    # evaluate reports the test sets' band coverage per calibration group
    metrics = mlflow.get_run(run_id).data.metrics
    in_band = (preds.q10 <= preds.volume) & (preds.volume <= preds.q90)
    assert np.isclose(
        metrics["location_test_band_coverage_never_counted"],
        in_band[preds.test_set == "location_test"].mean(),
    )
    assert np.isclose(
        metrics["time_test_band_coverage_counted_before"],
        in_band[preds.test_set == "time_test"].mean(),
    )


def test_no_held_out_or_confirmation_label_reaches_the_widenings(
    run_dir: Path,
) -> None:
    with_confirmation_set(run_dir)
    runs = []
    for value in (0, 100_000):
        write_examples(run_dir / "examples.parquet", held_out_volume=value)
        set_confirmation_volume(run_dir, value)
        preds, run_id = calibrated_run(run_dir, f"v{value}")
        runs.append((preds, mlflow.get_run(run_id).data.params))
    (zeros, zero_params), (huge, huge_params) = runs
    pd.testing.assert_frame_equal(
        zeros[["q10", "q50", "q90"]], huge[["q10", "q50", "q90"]]
    )
    for name in GROUPS.values():
        key = f"widening_{name}"
        assert zero_params[key] == huge_params[key]


def test_the_saved_model_stores_the_widenings_and_predict_applies_them(
    run_dir: Path,
) -> None:
    preds, run_id = calibrated_run(run_dir, "cal")
    saved = yaml.safe_load(
        (run_dir / "cal" / "model" / "calibration.yaml").read_text("utf-8")
    )
    params = mlflow.get_run(run_id).data.params
    for name in GROUPS.values():
        assert np.isclose(saved[name], float(params[f"widening_{name}"]))
    logged = {a.path for a in mlflow.MlflowClient().list_artifacts(run_id, "model")}
    assert "model/calibration.yaml" in logged
    predicted = predict_saved(run_dir, "cal")
    tests = preds[preds.test_set.isin(["location_test", "time_test"])]
    both = tests.merge(predicted, on=KEYS, suffixes=("", "_saved"))
    assert len(both) == len(tests)
    for q in ("q10", "q50", "q90"):
        np.testing.assert_allclose(both[f"{q}_saved"], both[q], rtol=1e-12)


def test_calibrate_band_is_for_lightgbm_only() -> None:
    with pytest.raises(ValidationError, match="calibrate_band"):
        ModelConfig(name="b", model="historical_average", seed=0, split="s.yaml",
                    calibrate_band=True)  # fmt: skip


def confirm_band(run_dir: Path, name: str) -> tuple[pd.DataFrame, str]:
    config = write_config(run_dir / f"{name}.yaml", **CALIBRATED)
    run_id = train(config, run_dir / "examples.parquet", run_dir / name,
                   run_dir / "mlflow", confirm=True)  # fmt: skip
    return read(run_dir / name / "predictions.parquet"), run_id


def test_the_confirm_step_reports_calibrated_band_coverage(run_dir: Path) -> None:
    with_confirmation_set(run_dir)
    preds, run_id = confirm_band(run_dir, "confirmed")
    # selection's three models only: no refit, no test set opened, no saved model
    assert set(preds.test_set) == {"validation", "confirmation"}
    assert not (run_dir / "confirmed" / "model").exists()
    full, full_id = calibrated_run(run_dir, "full")
    valid = preds.test_set == "validation"
    pd.testing.assert_frame_equal(
        preds[valid].reset_index(drop=True),
        full[full.test_set == "validation"].reset_index(drop=True),
    )
    params = mlflow.get_run(run_id).data.params
    full_params = mlflow.get_run(full_id).data.params
    for name in GROUPS.values():
        assert params[f"widening_{name}"] == full_params[f"widening_{name}"]
    # the Confirmation Set looks never counted, and its band is widened as such
    rows = preds[preds.test_set == "confirmation"]
    assert len(rows) == 7 * 12 and not rows.counted_before.any()
    in_band = (rows.q10 <= rows.volume) & (rows.volume <= rows.q90)
    metrics = mlflow.get_run(run_id).data.metrics
    assert np.isclose(metrics["confirmation_band_coverage"], in_band.mean())
    assert np.isclose(
        metrics["confirmation_band_coverage_never_counted"], in_band.mean()
    )
    assert mlflow.get_run(run_id).data.tags["confirm"] == "true"
    assert not any(k.startswith(("location_test", "time_test")) for k in metrics)


def test_the_confirm_step_keeps_confirmation_labels_out_of_fits_and_widenings(
    run_dir: Path,
) -> None:
    with_confirmation_set(run_dir)
    runs = []
    for value in (0, 100_000):
        set_confirmation_volume(run_dir, value)
        preds, run_id = confirm_band(run_dir, f"v{value}")
        runs.append((preds, mlflow.get_run(run_id).data.params))
    (zeros, zero_params), (huge, huge_params) = runs
    pd.testing.assert_frame_equal(
        zeros[["q10", "q50", "q90"]], huge[["q10", "q50", "q90"]]
    )
    for name in GROUPS.values():
        assert zero_params[f"widening_{name}"] == huge_params[f"widening_{name}"]


def test_q50_only_saves_no_model_and_predict_refuses_a_folder_without_one(
    run_dir: Path, capsys
) -> None:
    config = write_config(run_dir / "q50.yaml")
    train(
        config, run_dir / "examples.parquet", run_dir / "q50", run_dir / "mlflow",
        q50_only=True,
    )  # fmt: skip
    assert not (run_dir / "q50" / "model").exists()
    args = ["predict", str(run_dir / "q50" / "model"), "--examples"]
    out = str(run_dir / "out.parquet")
    assert main([*args, str(run_dir / "examples.parquet"), "--out", out]) == 1
    assert "no saved model" in capsys.readouterr().err


# --- Typed training settings and scaled stopping (issue #49) ---------------

BASE_HYPERPARAMETERS = {"num_leaves": 7, "min_data_in_leaf": 5}
TYPED = {"learning_rate": 0.05, "bagging_fraction": 0.5, "bagging_freq": 2,
         "lambda_l1": 3.0}  # fmt: skip


def saved_parameters(model_file: Path) -> dict[str, str]:
    """The ``[name: value]`` parameters LightGBM wrote into a saved model."""
    text = model_file.read_text("utf-8").split("parameters:")[1]
    pairs = (line.strip("[]").split(": ", 1) for line in text.splitlines())
    return {p[0]: p[1] for p in pairs if len(p) == 2}


def test_the_typed_settings_reach_lightgbm_and_are_logged(run_dir: Path) -> None:
    config = write_config(
        run_dir / "typed.yaml", hyperparameters=BASE_HYPERPARAMETERS, **TYPED
    )
    run_id = train(
        config, run_dir / "examples.parquet", run_dir / "typed", run_dir / "mlflow"
    )
    for name in ("q10", "q50", "q90"):
        saved = saved_parameters(run_dir / "typed" / "model" / f"{name}.txt")
        assert float(saved["learning_rate"]) == 0.05
        assert float(saved["bagging_fraction"]) == 0.5
        assert int(saved["bagging_freq"]) == 2
        assert float(saved["lambda_l1"]) == 3.0
    params = mlflow.get_run(run_id).data.params
    for key, value in TYPED.items():
        assert params[f"hp_{key}"] == str(value)


def test_each_typed_setting_changes_the_model(run_dir: Path) -> None:
    plain, _ = run_rounds(
        run_dir, "plain", hyperparameters=BASE_HYPERPARAMETERS, learning_rate=0.1
    )
    for setting in ({"bagging_fraction": 0.5, "bagging_freq": 1},
                    {"lambda_l1": 50.0}, {"learning_rate": 0.3}):  # fmt: skip
        changed, _ = run_rounds(
            run_dir, next(iter(setting)), hyperparameters=BASE_HYPERPARAMETERS,
            **({"learning_rate": 0.1} | setting),
        )  # fmt: skip
        assert not np.allclose(plain.q50, changed.q50), setting


STOPPING = {"num_boost_round": 400, "early_stopping_rounds": 1,
            "early_stopping_min_rounds": 20}  # fmt: skip


def test_at_0_05_the_minimum_rounds_and_patience_double(run_dir: Path) -> None:
    typed, params = run_rounds(
        run_dir, "typed", hyperparameters=BASE_HYPERPARAMETERS, learning_rate=0.05,
        **STOPPING,
    )  # fmt: skip
    assert (params["early_stopping_rounds_used"],
            params["early_stopping_min_rounds_used"]) == ("2", "40")  # fmt: skip
    # the same run with the learning rate in hyperparameters (unscaled) and the
    # stopping settings doubled by hand
    doubled, doubled_params = run_rounds(
        run_dir, "doubled",
        hyperparameters=BASE_HYPERPARAMETERS | {"learning_rate": 0.05},
        num_boost_round=400, early_stopping_rounds=2, early_stopping_min_rounds=40,
    )  # fmt: skip
    pd.testing.assert_frame_equal(typed, doubled)
    for key in ("best_iteration_q50", "rounds_trained_q50"):
        assert params[key] == doubled_params[key]
    # and doubling matters on this world: undoubled, the run stops sooner
    _, undoubled = run_rounds(
        run_dir, "undoubled",
        hyperparameters=BASE_HYPERPARAMETERS | {"learning_rate": 0.05}, **STOPPING,
    )  # fmt: skip
    assert int(undoubled["rounds_trained_q50"]) < int(params["rounds_trained_q50"])
    assert int(params["rounds_trained_q50"]) >= 40


def full_run(run_dir: Path, name: str, **fields) -> tuple[pd.DataFrame, dict]:
    config = write_config(run_dir / f"{name}.yaml", **fields)
    run_id = train(
        config, run_dir / "examples.parquet", run_dir / name, run_dir / "mlflow"
    )
    return read(run_dir / name / "predictions.parquet"), (
        mlflow.get_run(run_id).data.params
    )


def test_at_0_1_a_run_matches_part_2a_exactly(run_dir: Path) -> None:
    # part 2a's final stopping: a minimum, patience, a minimum improvement and
    # the square-root target, with the learning rate in hyperparameters
    part_2a = STOPPING | {"early_stopping_min_improvement": 0.5,
                          "target_transform": "sqrt"}  # fmt: skip
    before, before_params = full_run(
        run_dir, "part_2a",
        hyperparameters=BASE_HYPERPARAMETERS | {"learning_rate": 0.1}, **part_2a,
    )  # fmt: skip
    typed, params = full_run(
        run_dir, "typed", hyperparameters=BASE_HYPERPARAMETERS, learning_rate=0.1,
        **part_2a,
    )  # fmt: skip
    pd.testing.assert_frame_equal(
        before.drop(columns="model"), typed.drop(columns="model")
    )
    for q in ("q10", "q50", "q90"):
        for key in (f"best_iteration_{q}", f"rounds_trained_{q}"):
            assert params[key] == before_params[key]
        # stopping ended these fits, so it had to match to get here
        assert int(params[f"rounds_trained_{q}"]) < STOPPING["num_boost_round"]
    assert (
        params["early_stopping_min_delta"] == before_params["early_stopping_min_delta"]
    )
    for q in ("q10", "q50", "q90"):
        assert saved_trees(run_dir / "typed", q) == saved_trees(run_dir / "part_2a", q)


def saved_trees(run: Path, quantile: str) -> str:
    """A saved refit model's trees: its text before the parameters."""
    return (
        (run / "model" / f"{quantile}.txt").read_text("utf-8").split("parameters:")[0]
    )


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"learning_rate": 0}, "learning_rate"),
        ({"learning_rate": 1.5}, "learning_rate"),
        ({"bagging_fraction": 0}, "bagging_fraction"),
        ({"bagging_fraction": 0.5}, "bagging_freq"),
        ({"bagging_freq": 1}, "bagging_fraction"),
        ({"bagging_fraction": 0.5, "bagging_freq": 0}, "bagging_freq"),
        ({"lambda_l1": -1}, "lambda_l1"),
        # set twice: typed and in hyperparameters, by name or alias
        ({"learning_rate": 0.1}, "learning_rate"),  # write_config's 0.1
        (
            {"lambda_l1": 1, "hyperparameters": {"reg_alpha": 1}},
            "reg_alpha",
        ),
        (
            {"bagging_fraction": 0.5, "bagging_freq": 1,
             "hyperparameters": {"subsample": 0.5}},
            "subsample",
        ),  # fmt: skip
    ],
)
def test_a_bad_typed_setting_is_refused_naming_it(
    tmp_path: Path, fields: dict, message: str
) -> None:
    config = write_config(tmp_path / "bad.yaml", **fields)
    with pytest.raises(BuildError, match=message):
        load_model_config(config)


@pytest.mark.parametrize("field", ["learning_rate", "lambda_l1"])
def test_the_typed_settings_are_lightgbm_only(field: str) -> None:
    with pytest.raises(ValidationError, match=field):
        ModelConfig(
            name="b", model="historical_average", seed=0, split="s.yaml",
            **{field: 0.1},
        )  # fmt: skip


def test_every_committed_config_still_validates() -> None:
    searches = sorted((CONFIGS / "search").glob("*.yaml"))
    configs = sorted(set(CONFIGS.rglob("*.yaml")) - set(searches))
    assert len(configs) > 40
    # The only configs from after #49: the bases of the searches, their
    # searched settings (#53) and its reseeded copies (#57).
    bases = {load_search_settings(path).base_config.resolve() for path in searches}
    assert bases
    bases |= {p.resolve() for p in CONFIGS.rglob("lightgbm_part2b_searched*.yaml")}
    for path in configs:
        config = load_model_config(path)
        typed = {"learning_rate": 0.1} if path.resolve() in bases else {}
        assert config.typed_parameters == typed
        assert config.stopping_scale == 1


def test_part_2a_s_final_config_keeps_its_stopping_with_a_typed_rate() -> None:
    config = load_model_config(CONFIGS / "ablation" / "lightgbm_part2a_kept_sqrt.yaml")
    assert config.learning_rate is None  # as committed: in hyperparameters
    assert config.hyperparameters["learning_rate"] == 0.1
    hyperparameters = dict(config.hyperparameters)
    typed = config.model_copy(
        update={"learning_rate": hyperparameters.pop("learning_rate"),
                "hyperparameters": hyperparameters}
    )  # fmt: skip
    for c in (config, typed):
        assert (c.scaled_early_stopping_rounds,
                c.scaled_early_stopping_min_rounds) == (500, 2000)  # fmt: skip


def test_stopping_scales_by_0_1_over_the_learning_rate() -> None:
    def config(**fields) -> ModelConfig:
        return ModelConfig(
            name="c", model="lightgbm", features=["hour"], seed=0, split="s.yaml",
            early_stopping_rounds=500, early_stopping_min_rounds=2000,
            early_stopping_min_improvement=0.05, **fields,
        )  # fmt: skip

    def stopping(c: ModelConfig) -> tuple:
        return (c.scaled_early_stopping_rounds, c.scaled_early_stopping_min_rounds,
                c.early_stopping_min_improvement)  # fmt: skip

    # spec #40 user story 52: a 4,000-round minimum and a patience of 1,000
    assert stopping(config(learning_rate=0.05)) == (1000, 4000, 0.05)
    assert stopping(config(learning_rate=0.1)) == (500, 2000, 0.05)
    assert stopping(config(learning_rate=0.08)) == (625, 2500, 0.05)
    # unset, or in hyperparameters as before #49: unscaled
    assert stopping(config()) == (500, 2000, 0.05)
    legacy = config(hyperparameters={"learning_rate": 0.05})
    assert stopping(legacy) == (500, 2000, 0.05)


# --- Settings for each quantile model (ADR-0015 amendment 1) ----------------

SHARED = {"hyperparameters": BASE_HYPERPARAMETERS, "learning_rate": 0.1,
          "bagging_fraction": 0.8, "bagging_freq": 1}  # fmt: skip
Q90 = {"learning_rate": 0.05, "bagging_fraction": 0.5, "lambda_l1": 3.0,
       "hyperparameters": {"num_leaves": 3}}  # fmt: skip
Q90_WHOLE = {"learning_rate": 0.05, "bagging_fraction": 0.5, "bagging_freq": 1,
             "lambda_l1": 3.0,
             "hyperparameters": BASE_HYPERPARAMETERS | {"num_leaves": 3}}  # fmt: skip


def test_a_quantile_s_settings_train_only_its_model(run_dir: Path) -> None:
    shared, shared_params = full_run(run_dir, "shared", **SHARED, **STOPPING)
    whole, whole_params = full_run(run_dir, "whole", **Q90_WHOLE, **STOPPING)
    _, params = full_run(
        run_dir, "mixed", quantile_settings={"q90": Q90}, **SHARED, **STOPPING
    )
    # q10 and q50 are the shared config's refit models, q90 is that of a config
    # whose shared settings are q90's, min_data_in_leaf and bagging_freq
    # included, which the entry leaves to the shared settings.
    for q, run, its_params in [("q10", "shared", shared_params),
                               ("q50", "shared", shared_params),
                               ("q90", "whole", whole_params)]:  # fmt: skip
        assert saved_trees(run_dir / "mixed", q) == saved_trees(run_dir / run, q)
        for key in (f"best_iteration_{q}", f"rounds_trained_{q}"):
            assert params[key] == its_params[key]
    assert saved_trees(run_dir / "shared", "q90") != saved_trees(
        run_dir / "whole", "q90"
    )
    saved = saved_parameters(run_dir / "mixed" / "model" / "q90.txt")
    assert (saved["num_leaves"], saved["min_data_in_leaf"]) == ("3", "5")
    # MLflow has what each model trained with, its scaled stopping included
    assert params["hp_learning_rate"] == "0.1"
    logged = {
        q: [params[f"{name}_{q}"] for name in (
            "hp_learning_rate", "hp_bagging_fraction", "hp_bagging_freq",
            "hp_num_leaves", "hp_min_data_in_leaf", "early_stopping_rounds_used",
            "early_stopping_min_rounds_used")]
        for q in ("q10", "q50", "q90")
    }  # fmt: skip
    assert logged == {
        "q10": ["0.1", "0.8", "1", "7", "5", "1", "20"],
        "q50": ["0.1", "0.8", "1", "7", "5", "1", "20"],
        "q90": ["0.05", "0.5", "1", "3", "5", "2", "40"],
    }
    assert params["hp_lambda_l1_q90"] == "3.0"
    assert "hp_lambda_l1_q10" not in params
    # and a config without the section logs none of these
    assert not any(k.endswith(("_used_q50", "leaves_q50")) for k in shared_params)


def test_q50_only_and_confirm_use_the_quantile_s_settings(run_dir: Path) -> None:
    with_confirmation_set(run_dir)
    entry = {"learning_rate": 0.05, "hyperparameters": {"num_leaves": 3}}
    whole = {"learning_rate": 0.05,
             "hyperparameters": BASE_HYPERPARAMETERS | {"num_leaves": 3}}  # fmt: skip
    shared = {"learning_rate": 0.1, "hyperparameters": BASE_HYPERPARAMETERS}
    configs = {
        "mixed": shared | {"quantile_settings": {"q50": entry}},
        "whole": whole,
        "shared": shared,
    }
    for q50_only in (True, False):
        q50 = {}
        for name, fields in configs.items():
            path = write_config(run_dir / f"{name}.yaml", **fields)
            out = run_dir / f"{name}_{q50_only}"
            train(path, run_dir / "examples.parquet", out, run_dir / "mlflow",
                  q50_only=q50_only, confirm=True)  # fmt: skip
            curve = pd.read_parquet(out / "validation_curve.parquet")
            q50[name] = curve.validation_pinball_loss
        pd.testing.assert_series_equal(q50["mixed"], q50["whole"])
        assert not q50["mixed"].equals(q50["shared"])


@pytest.mark.parametrize(
    ("section", "message"),
    [
        ({"q25": {"learning_rate": 0.1}}, "q25"),
        ({"q10": {"num_boost_round": 5}}, "num_boost_round"),
        ({"q10": {"learning_rate": 2}}, "learning_rate"),
        ({"q90": {"hyperparameters": {"objective": "l2"}}}, "objective"),
        # checked once combined with the shared settings
        ({"q90": {"bagging_fraction": 0.5}}, "bagging_freq"),
        ({"q90": {"learning_rate": 0.05}}, "learning_rate"),  # shared has it
    ],
)
def test_a_bad_quantile_setting_is_refused_naming_it(
    tmp_path: Path, section: dict, message: str
) -> None:
    config = write_config(tmp_path / "bad.yaml", quantile_settings=section)
    with pytest.raises(BuildError, match=message):
        load_model_config(config)


def test_quantile_settings_are_lightgbm_only() -> None:
    with pytest.raises(ValidationError, match="quantile_settings"):
        ModelConfig(
            name="b", model="historical_average", seed=0, split="s.yaml",
            quantile_settings={"q10": {"lambda_l1": 1}},
        )  # fmt: skip


# --- Each quantile model's own minimum improvement (spec #40, story 49) -----


def test_each_model_can_stop_on_its_own_share_of_the_minimum_improvement(
    run_dir: Path,
) -> None:
    fields = {
        "num_boost_round": 400,
        "early_stopping_rounds": 1,
        "hyperparameters": BASE_HYPERPARAMETERS,
        "target_transform": "sqrt",
    }
    same, same_params = full_run(
        run_dir, "same", early_stopping_min_improvement=4, **fields
    )
    _, params = full_run(
        run_dir, "shares", early_stopping_min_improvement=4,
        min_improvement_by_quantile=True, **fields,
    )  # fmt: skip
    shared = float(same_params["early_stopping_min_delta"])
    for q, share in [("q10", 0.43), ("q50", 1), ("q90", 0.58)]:
        assert float(same_params[f"early_stopping_min_delta_{q}"]) == shared
        own = float(params[f"early_stopping_min_delta_{q}"])
        assert np.isclose(own, share * shared)
    assert float(params["early_stopping_min_delta"]) == shared  # q50's, as before
    assert params["hp_min_improvement_by_quantile"] == "True"
    assert "hp_min_improvement_by_quantile" in same_params
    assert saved_trees(run_dir / "shares", "q50") == saved_trees(
        run_dir / "same", "q50"
    )
    # q10 stops where a config with 0.43 of the minimum improvement stops it
    _, scaled = full_run(
        run_dir, "scaled", early_stopping_min_improvement=4 * 0.43, **fields
    )
    assert params["best_iteration_q10"] == scaled["best_iteration_q10"]
    assert params["best_iteration_q10"] != same_params["best_iteration_q10"]


@pytest.mark.parametrize(
    "fields",
    [{}, {"model": "historical_average", "features": [], "hyperparameters": {}}],
)
def test_a_minimum_improvement_by_quantile_needs_lightgbm_and_sqrt(
    tmp_path: Path, fields: dict
) -> None:
    config = write_config(
        tmp_path / "bad.yaml", min_improvement_by_quantile=True, **fields
    )
    with pytest.raises(BuildError, match="min_improvement_by_quantile") as error:
        load_model_config(config)
    assert "Extra inputs" not in str(error.value)
