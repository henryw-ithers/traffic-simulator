"""``traffic-sim search SETTINGS`` seam tests (issue #51, ADR-0018): the settings
search on the train tests' tiny world (``test_train``), a few tries each."""

import subprocess
import sys
from pathlib import Path

import mlflow
import numpy as np
import optuna
import pandas as pd
import pytest
import yaml

import traffic_sim.search
from test_train import SPLIT, write_config, write_examples
from traffic_sim.cli import main
from traffic_sim.model_config import load_model_config
from traffic_sim.raw import BuildError
from traffic_sim.search import pruning_point, search, study_of

SETTINGS = {
    "name": "search_q50",
    "base_config": "base.yaml",
    "quantile": "q50",
    "seed": 3,
    "time_budget_hours": 1,
    "max_tries": 5,
    "uncut_tries": 3,
    "pruning_candidates": [5, 10, 20],
    "min_rank_correlation": 0.9,
    "bagging_freq": 1,
    "ranges": {
        "num_leaves": {"low": 3, "high": 15},
        "min_data_in_leaf": {"low": 2, "high": 20, "log": True},
        "feature_fraction": {"low": 0.5, "high": 1.0},
        "bagging_fraction": {"low": 0.5, "high": 1.0},
        "lambda_l2": {"low": 0.001, "high": 10, "log": True},
        "lambda_l1": {"low": 0.001, "high": 10, "log": True},
        "learning_rate": {"low": 0.05, "high": 0.1},
    },
}


@pytest.fixture()
def world(tmp_path: Path) -> Path:
    (tmp_path / "split.yaml").write_text(SPLIT.model_dump_json())  # JSON is YAML
    write_examples(tmp_path / "examples.parquet")
    write_config(tmp_path / "base.yaml")
    return tmp_path


def write_settings(world: Path, name: str = "settings", **fields) -> Path:
    path = world / f"{name}.yaml"
    path.write_text(yaml.safe_dump(SETTINGS | fields), encoding="utf-8")
    return path


def run_search(world: Path, out: str = "search", **fields) -> Path:
    settings = write_settings(world, out, **fields)
    return search(settings, world / "examples.parquet", world / out, world / "mlflow")


def tries(out: Path) -> list[tuple]:
    return [
        (t.state, t.params, t.value) for t in study_of(out).get_trials(deepcopy=False)
    ]


def test_the_same_seed_and_settings_give_the_same_tries_and_winner(
    world: Path,
) -> None:
    first, second = run_search(world, "a"), run_search(world, "b")
    assert len(tries(world / "a")) == 5
    assert tries(world / "a") == tries(world / "b")
    assert first.read_text() == second.read_text()
    other = run_search(world, "c", seed=4)
    assert tries(world / "c") != tries(world / "a")
    assert other.is_file()


def test_every_try_is_a_child_run_of_the_search_run(world: Path) -> None:
    run_search(world, max_tries=4, pruning_candidates=[1, 2], min_rank_correlation=-1)
    study = study_of(world / "search")
    mlflow.set_tracking_uri(f"sqlite:///{(world / 'mlflow' / 'mlflow.db').as_posix()}")
    parent = mlflow.get_run(study.user_attrs["mlflow_run_id"])
    assert parent.data.tags["search"] == "true"
    assert "best_validation_pinball_loss" in parent.data.metrics
    children = mlflow.search_runs(
        experiment_ids=[parent.info.experiment_id],
        filter_string=f"tags.mlflow.parentRunId = '{parent.info.run_id}'",
        output_format="list",
    )
    assert sorted(int(c.data.params["try"]) for c in children) == [0, 1, 2, 3]
    for child in children:
        trial = study.trials[int(child.data.params["try"])]
        assert float(child.data.params["num_leaves"]) == trial.params["num_leaves"]
        if trial.state == optuna.trial.TrialState.COMPLETE:
            assert child.data.tags["state"] == "complete"
            loss = child.data.metrics["validation_pinball_loss"]
            assert loss == pytest.approx(trial.value)
        else:
            assert child.data.tags["state"] == "pruned"
            assert "pruned_at_round" in child.data.metrics


def test_uncut_tries_run_first_and_no_try_is_cut_if_the_ranking_never_settles(
    world: Path,
) -> None:
    run_search(world, max_tries=6)
    study = study_of(world / "search")
    assert study.user_attrs["pruning_point"] is None  # 3 tries never rank alike
    uncut = [t.user_attrs["uncut"] for t in study.trials]
    assert uncut == [True] * 3 + [False] * 3
    for t in study.trials[:3]:  # their losses at every candidate, from the curve
        assert sorted(t.intermediate_values) == [5, 10, 20]
        curve = pd.read_parquet(
            world / "search" / "curves" / f"try_{t.number:04d}.parquet"
        )
        at = round(10 * 0.1 / t.params["learning_rate"])
        loss = curve.validation_pinball_loss[curve["round"] == at].item()
        assert t.intermediate_values[10] == pytest.approx(loss)
    assert all(t.state == optuna.trial.TrialState.COMPLETE for t in study.trials)
    assert not any("checked_at_round" in t.user_attrs for t in study.trials)


def test_a_settled_pruning_point_is_checked_in_rounds_at_learning_rate_0_1(
    world: Path,
) -> None:
    # every try at learning rate 0.05: point x 0.1 / 0.05 = twice the point
    ranges = SETTINGS["ranges"] | {"learning_rate": {"low": 0.05, "high": 0.050001}}
    run_search(world, max_tries=8, pruning_candidates=[3, 6],
               min_rank_correlation=-1, ranges=ranges)  # fmt: skip
    study = study_of(world / "search")
    point = study.user_attrs["pruning_point"]
    assert point in (3, 6)
    later = study.trials[3:]
    assert {t.user_attrs["checked_at_round"] for t in later} == {2 * point}
    assert all(sorted(t.intermediate_values) == [point] for t in later)
    pruned = [t for t in later if t.state == optuna.trial.TrialState.PRUNED]
    for t in later:
        others = [
            u.intermediate_values[point]
            for u in study.trials[: t.number]
            if u.state == optuna.trial.TrialState.COMPLETE
        ]
        worst = t.intermediate_values[point] > np.percentile(others, 75)
        assert (t in pruned) == worst


def test_the_pruning_point_is_the_earliest_settled_candidate() -> None:
    final = pd.Series([1.0, 2.0, 3.0, 4.0])
    losses = pd.DataFrame(
        {250: [4.0, 3.0, 2.0, 1.0],  # ranked backwards
         500: [11.0, 12.0, 14.0, 13.0],  # Spearman 0.8
         1000: [11.0, 12.0, 13.0, 14.0],  # agrees
         2000: [1.0, 2.0, 3.0, 4.0]}
    )  # fmt: skip
    assert pruning_point(losses, final, 0.9) == 1000
    assert pruning_point(losses, final, 0.75) == 500
    assert pruning_point(losses[[250]], final, 0.9) is None  # never settles


def test_the_pruning_point_waits_while_the_best_try_is_in_the_worst_quarter() -> None:
    final = pd.Series(np.arange(10.0))
    early = np.r_[100.0, np.arange(1.0, 10.0)]  # best try last; Spearman 0.45
    losses = pd.DataFrame({250: early, 500: np.arange(10.0)})
    assert pruning_point(losses, final, 0.4) == 500


def test_the_time_budget_stops_the_search_and_a_resume_keeps_to_it(
    world: Path,
) -> None:
    budget = 0.01 / 3600  # a hundredth of a second: the first try takes longer
    for _ in range(2):  # the second time there's nothing left to spend
        with pytest.raises(BuildError, match="no finished try"):
            run_search(world, max_tries=None, time_budget_hours=budget)
        [only] = study_of(world / "search").trials
        assert only.user_attrs["stopped_by_budget_at_round"] == 1


def test_a_try_running_when_the_budget_runs_out_is_stopped_and_never_counts(
    world: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, started, reads = traffic_sim.search.quantile_lightgbm, [], []

    def counted(*args, **kwargs):
        started.append(1)
        return real(*args, **kwargs)

    def clock() -> float:  # the hour's budget runs out in the third try's round 5
        if len(started) == 3:
            reads.append(1)
        return 4000.0 if len(reads) >= 5 else 0.0

    monkeypatch.setattr(traffic_sim.search, "quantile_lightgbm", counted)
    monkeypatch.setattr(traffic_sim.search, "monotonic", clock)
    # the candidate is reached at round 1 or 2, before the budget runs out
    run_search(world, pruning_candidates=[1], min_rank_correlation=-1)
    study = study_of(world / "search")
    assert [t.state.name for t in study.trials] == ["COMPLETE", "COMPLETE", "FAIL"]
    stopped = study.trials[2]
    assert stopped.value is None
    assert stopped.user_attrs["stopped_by_budget_at_round"] == 5
    assert not (world / "search" / "curves" / "try_0002.parquet").exists()
    assert "pruning_point" not in study.user_attrs  # waits for 3 finished tries
    mlflow.set_tracking_uri(f"sqlite:///{(world / 'mlflow' / 'mlflow.db').as_posix()}")
    [run] = mlflow.search_runs(search_all_experiments=True, output_format="list",
                               filter_string="params.try = '2'")  # fmt: skip
    assert run.data.tags["state"] == "stopped by the time budget"
    assert "validation_pinball_loss" not in run.data.metrics

    monkeypatch.undo()
    run_search(world, pruning_candidates=[1], min_rank_correlation=-1)
    resumed = study_of(world / "search").trials
    assert [t.state.name for t in resumed].count("FAIL") == 1 and len(resumed) == 6
    assert resumed[3].user_attrs["uncut"]  # the stopped try wasn't one of the 3


def test_an_interrupted_search_resumes_where_it_stopped(
    world: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    whole = run_search(world, "whole")
    real, calls = traffic_sim.search.quantile_lightgbm, []

    def interrupted(*args, **kwargs):
        calls.append(1)
        if len(calls) == 3:
            raise KeyboardInterrupt
        return real(*args, **kwargs)

    monkeypatch.setattr(traffic_sim.search, "quantile_lightgbm", interrupted)
    with pytest.raises(KeyboardInterrupt):
        run_search(world)
    monkeypatch.setattr(traffic_sim.search, "quantile_lightgbm", real)
    run_search(world)
    study = study_of(world / "search")
    states = [t.state.name for t in study.trials]
    assert states.count("FAIL") == 1 and len(states) == 6  # 5 finished tries
    first_two = [t.params for t in study.trials[:2]]
    assert first_two == [t.params for t in study_of(world / "whole").trials[:2]]
    assert len({str(t.params) for t in study.trials}) == 6  # none redrawn
    mlflow.set_tracking_uri(f"sqlite:///{(world / 'mlflow' / 'mlflow.db').as_posix()}")
    runs = mlflow.search_runs(search_all_experiments=True, output_format="list",
                              filter_string="tags.search = 'true'")  # fmt: skip
    assert len(runs) == 2  # this search's one run, resumed, and the whole one's
    assert whole.is_file()


def test_a_resume_with_changed_settings_is_refused(world: Path) -> None:
    run_search(world, max_tries=1)
    with pytest.raises(BuildError, match="other settings"):
        run_search(world, max_tries=2, seed=9)


def test_the_winner_is_a_model_config_that_trains_without_optuna(
    world: Path,
) -> None:
    winner = run_search(world, max_tries=3)
    study = study_of(world / "search")
    config = load_model_config(winner)
    best = study.best_trial.params
    assert config.learning_rate == best["learning_rate"]  # typed: stopping scales
    assert "learning_rate" not in config.hyperparameters
    assert config.bagging_fraction == best["bagging_fraction"]
    assert config.bagging_freq == 1
    assert config.lambda_l1 == best["lambda_l1"]
    for name in ("num_leaves", "min_data_in_leaf", "feature_fraction", "lambda_l2"):
        assert config.hyperparameters[name] == best[name]
    base = load_model_config(world / "base.yaml")
    assert config.features == base.features and config.split == base.split
    code = f"""import sys
sys.modules["optuna"] = None  # importing optuna now fails
from traffic_sim.train import train
train({str(winner)!r}, {str(world / "examples.parquet")!r},
      {str(world / "final")!r}, {str(world / "mlflow")!r})
"""
    subprocess.run([sys.executable, "-c", code], check=True)
    assert (world / "final" / "model" / "q50.txt").is_file()


def test_q10_is_searched_on_its_own_pinball_loss(world: Path) -> None:
    run_search(world, quantile="q10", max_tries=2)
    curve = pd.read_parquet(world / "search" / "curves" / "try_0000.parquet")
    trial = study_of(world / "search").trials[0]
    q50 = run_search(world, "q50", max_tries=2)
    assert q50.is_file()
    q50_curve = pd.read_parquet(world / "q50" / "curves" / "try_0000.parquet")
    assert trial.value == pytest.approx(curve.validation_pinball_loss.min(), rel=0.2)
    assert not curve.validation_pinball_loss.equals(q50_curve.validation_pinball_loss)


def test_cli_search(world: Path, capsys) -> None:
    settings = write_settings(world, max_tries=1)
    assert main(["search", str(settings), "--examples",
                 str(world / "examples.parquet"), "--out-dir", str(world / "s"),
                 "--mlflow-dir", str(world / "mlflow")]) == 0  # fmt: skip
    assert "winner.yaml" in capsys.readouterr().out
    bad = write_settings(world, "bad", quantile="q25")
    assert main(["search", str(bad)]) == 1
    assert "bad.yaml" in capsys.readouterr().err


def test_a_base_config_s_quantile_settings_leave_an_ordinary_winner(
    world: Path,
) -> None:
    base = yaml.safe_load((world / "base.yaml").read_text())
    base["quantile_settings"] = {
        "q10": {"hyperparameters": {"max_depth": 2}},
        "q90": {"hyperparameters": {"max_depth": 3}},
    }
    (world / "base.yaml").write_text(yaml.safe_dump(base))
    winner = load_model_config(run_search(world, quantile="q10", max_tries=1))
    assert winner.quantile_settings is None
    assert winner.hyperparameters["max_depth"] == 2


def test_a_search_stops_its_quantile_on_its_share_of_the_minimum_improvement(
    world: Path,
) -> None:
    write_config(
        world / "base.yaml", target_transform="sqrt",
        early_stopping_min_improvement=2, min_improvement_by_quantile=True,
    )  # fmt: skip
    min_delta = {}
    for q in ("q10", "q50", "q90"):
        winner = run_search(world, q, quantile=q, max_tries=1)
        assert load_model_config(winner).min_improvement_by_quantile
        mlflow.set_tracking_uri(
            f"sqlite:///{(world / 'mlflow' / 'mlflow.db').as_posix()}"
        )
        [run] = mlflow.search_runs(
            search_all_experiments=True, output_format="list",
            filter_string=f"params.try = '0' and params.quantile = '{q}'",
        )  # fmt: skip
        min_delta[q] = run.data.metrics["early_stopping_min_delta"]
    assert min_delta["q50"] > 0
    assert min_delta["q10"] == pytest.approx(0.43 * min_delta["q50"])
    assert min_delta["q90"] == pytest.approx(0.58 * min_delta["q50"])
