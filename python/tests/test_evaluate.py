"""Evaluate seam tests (issue #15): write a predictions table, run ``evaluate``,
read the metrics table.

Fixture, model ``baseline`` on the ``location`` test set (hand-computed):

| row | volume | q10 | q50 | q90 | abs error | GEH        | in band |
|-----|--------|-----|-----|-----|-----------|------------|---------|
| 1   | 100    | 80  | 90  | 120 | 10        | 1.03 (<5)  | yes     |
| 2   | 0      | 0   | 0   | 5   | 0         | 0 (m+c=0)  | yes     |
| 3   | 400    | 200 | 300 | 350 | 100       | 5.35 (>=5) | no      |
| 4   | 50     | 40  | 50  | 50  | 0         | 0          | yes (edge) |

Model ``lightgbm`` has one ``time`` row: volume 100, band 90 to 110, q50 100.

Headline slice (signalized and peak): row 1 only. Row 3 is peak but not
signalized; rows 2 and 4 are signalized but off-peak.
"""

from pathlib import Path

import duckdb
import pytest

from traffic_sim.cli import main
from traffic_sim.evaluate import PREDICTION_COLUMNS, evaluate
from traffic_sim.raw import BuildError

# model, test_set, volume, q10, q50, q90, never_counted, road_class_group,
# years_since_last_count, is_peak, is_signalized
ROWS = [
    ("baseline", "location", 100, 80, 90, 120, True, "arterial", None, True, True),
    ("baseline", "location", 0, 0, 0, 5, False, "local", 1.5, False, True),
    ("baseline", "location", 400, 200, 300, 350, False, "arterial", 4.0, True, False),
    ("baseline", "location", 50, 40, 50, 50, False, "local", 12.0, False, True),
    ("lightgbm", "time", 100, 90, 100, 110, False, "arterial", 3.0, True, True),
]


def write_predictions(path: Path, rows: list[tuple], columns=PREDICTION_COLUMNS):
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE p (model VARCHAR, test_set VARCHAR, volume DOUBLE, q10 DOUBLE,"
        " q50 DOUBLE, q90 DOUBLE, never_counted BOOLEAN, road_class_group VARCHAR,"
        " years_since_last_count DOUBLE, is_peak BOOLEAN, is_signalized BOOLEAN)"
    )
    con.executemany(f"INSERT INTO p VALUES ({', '.join('?' * 11)})", rows)
    con.execute(f"COPY (SELECT {', '.join(columns)} FROM p) TO '{path}'")


def metrics(path: Path) -> dict[tuple, tuple]:
    rows = duckdb.connect().execute(f"SELECT * FROM '{path}'").fetchall()
    return {row[:4]: tuple(row[4:]) for row in rows}


@pytest.fixture
def result(tmp_path: Path) -> dict[tuple, tuple]:
    predictions, out = tmp_path / "predictions.parquet", tmp_path / "metrics.parquet"
    write_predictions(predictions, ROWS)
    evaluate(predictions, out)
    return metrics(out)


def test_metrics_per_test_set_match_hand_computed_values(result):
    # n, mae, geh_under_5_share, band_coverage
    assert result["baseline", "location", "all", "all"] == (4, 27.5, 0.75, 0.75)
    assert result["lightgbm", "time", "all", "all"] == (1, 0.0, 1.0, 1.0)


def test_metrics_per_slice(result):
    def baseline(slice_name, value):
        return result["baseline", "location", slice_name, value]

    assert baseline("peak", "true") == (2, 55.0, 0.5, 0.5)
    assert baseline("peak", "false") == (2, 0.0, 1.0, 1.0)
    assert baseline("never_counted", "true") == (1, 10.0, 1.0, 1.0)
    assert baseline("never_counted", "false") == (3, 100 / 3, 2 / 3, 2 / 3)
    assert baseline("road_class_group", "arterial") == (2, 55.0, 0.5, 0.5)
    assert baseline("road_class_group", "local") == (2, 0.0, 1.0, 1.0)
    assert baseline("years_since_last_count", "never counted") == (1, 10.0, 1.0, 1.0)
    assert baseline("years_since_last_count", "0-3") == (1, 0.0, 1.0, 1.0)
    assert baseline("years_since_last_count", "3-6") == (1, 100.0, 0.0, 0.0)
    assert baseline("years_since_last_count", "11+") == (1, 0.0, 1.0, 1.0)
    assert baseline("headline", "true") == (1, 10.0, 1.0, 1.0)
    assert baseline("headline", "false") == (3, 100 / 3, 2 / 3, 2 / 3)
    # without a counted_before column, a row is counted before unless it is
    # never_counted or has no years since its last count (row 1)
    assert baseline("calibration_group", "never counted") == (1, 10.0, 1.0, 1.0)
    assert baseline("calibration_group", "counted before") == (
        3, 100 / 3, 2 / 3, 2 / 3,
    )  # fmt: skip
    # 1 + 2 + 2 + 2 + 4 + 2 + 2 values for this model and test set
    assert sum(1 for key in result if key[:2] == ("baseline", "location")) == 15


def test_missing_column_fails_with_a_clear_message(tmp_path: Path):
    predictions = tmp_path / "predictions.parquet"
    columns = [c for c in PREDICTION_COLUMNS if c != "q90"]
    write_predictions(predictions, ROWS, columns)
    with pytest.raises(BuildError, match="missing column q90"):
        evaluate(predictions, tmp_path / "metrics.parquet")


def test_cli_writes_metrics_next_to_predictions(tmp_path: Path):
    predictions = tmp_path / "predictions.parquet"
    write_predictions(predictions, ROWS)
    assert main(["evaluate", str(predictions)]) == 0
    assert metrics(tmp_path / "metrics.parquet")["lightgbm", "time", "all", "all"]


def test_negative_prediction_is_a_flow_of_zero_for_geh(tmp_path: Path):
    predictions, out = tmp_path / "predictions.parquet", tmp_path / "metrics.parquet"
    write_predictions(
        predictions,
        [("lightgbm", "time", 0, -20, -10, 5, False, "local", 1.0, False, True)],
    )
    evaluate(predictions, out)
    assert metrics(out)["lightgbm", "time", "all", "all"] == (1, 10.0, 1.0, 1.0)


def test_never_counted_rows_are_never_counted_whatever_their_years(tmp_path: Path):
    # a location test intersection: the City counted it 4 years earlier, but the
    # model never saw that count
    predictions, out = tmp_path / "predictions.parquet", tmp_path / "metrics.parquet"
    write_predictions(
        predictions,
        [("baseline", "location", 100, 80, 90, 120, True, "arterial", 4.0, True, True)],
    )
    evaluate(predictions, out)
    got = metrics(out)
    assert got["baseline", "location", "years_since_last_count", "never counted"]
    assert ("baseline", "location", "years_since_last_count", "3-6") not in got


def test_band_coverage_per_calibration_group_reads_counted_before(tmp_path: Path):
    # The calibration group is what the model saw: a validation row at an unseen
    # intersection has years since its last count in the examples, but its
    # history was blanked, and its counted_before column says so.
    predictions, out = tmp_path / "predictions.parquet", tmp_path / "metrics.parquet"
    write_predictions(predictions, ROWS)
    grouped = tmp_path / "grouped.parquet"
    duckdb.connect().execute(f"""COPY (
        SELECT *, volume IN (0, 100) AND NOT never_counted AS counted_before
        FROM '{predictions}') TO '{grouped}'""")
    evaluate(grouped, out)
    got = metrics(out)
    # baseline: row 2 counted before; rows 1, 3 and 4 never counted
    group = ("baseline", "location", "calibration_group")
    assert got[(*group, "counted before")] == (1, 0.0, 1.0, 1.0)
    assert got[(*group, "never counted")] == (3, 110 / 3, 2 / 3, 2 / 3)
    assert got["lightgbm", "time", "calibration_group", "counted before"] == (
        1, 0.0, 1.0, 1.0,
    )  # fmt: skip


def write_filled(tmp_path: Path, name: str, q50_shift: int) -> Path:
    """``ROWS``'s predictions, q50 shifted, with two examples columns: both
    filled on volume 100's rows, ``lanes`` alone blank on volume 0's, and
    ``trips`` blank on the rest."""
    plain, out = tmp_path / "plain.parquet", tmp_path / f"{name}.parquet"
    write_predictions(plain, ROWS)
    duckdb.connect().execute(f"""COPY (
        SELECT * REPLACE (q50 + {q50_shift} AS q50),
            CASE WHEN volume > 0 THEN 2 END AS lanes,
            CASE WHEN volume <= 100 AND volume <> 50 THEN 5.5 END AS trips
        FROM '{plain}') TO '{out}'""")
    return out


def test_filled_splits_rows_by_whether_the_named_columns_are_all_filled(
    tmp_path: Path,
):
    out = tmp_path / "metrics.parquet"
    evaluate(write_filled(tmp_path, "a", 0), out, filled=["lanes", "trips"])
    got = metrics(out)
    split = ("baseline", "location", "filled: lanes, trips")
    assert got[(*split, "all filled")] == (1, 10.0, 1.0, 1.0)  # row 1
    assert got[(*split, "any blank")] == (3, 100 / 3, 2 / 3, 2 / 3)
    # another run's predictions are split into the same rows
    evaluate(write_filled(tmp_path, "b", 10), out, filled=["lanes", "trips"])
    got = metrics(out)
    assert got[(*split, "all filled")] == (1, 0.0, 1.0, 1.0)
    assert got[(*split, "any blank")][0] == 3


def test_cli_filled_names_the_columns(tmp_path: Path, capsys):
    predictions = write_filled(tmp_path, "a", 0)
    assert main(["evaluate", str(predictions), "--filled", "lanes"]) == 0
    got = metrics(tmp_path / "metrics.parquet")
    assert got["baseline", "location", "filled: lanes", "any blank"][0] == 1
    assert main(["evaluate", str(predictions), "--filled", "lane"]) == 1
    assert "missing column lane" in capsys.readouterr().err
