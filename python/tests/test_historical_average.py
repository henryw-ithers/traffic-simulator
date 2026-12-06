"""Historical-average baseline seam tests (issue #17): write a fixture examples
table and a hand-made split, run the baseline (directly or
through a Model Config), read the predictions.

Split: intersection 2 is the location test set, intersection 5 a validation
intersection; cut-off 2025-01-01; 2024 rows are validation. Validation rows are
predicted from training rows; test rows from training and validation rows (the
refit). Tuesdays are weekdays, 2019-05-11 is a Saturday. Percentiles are
DuckDB's ``quantile_cont`` (linear between the sorted values).

Intersection 1 (Major Arterial / Minor Arterial), N thru at 08:00 on weekdays:
training 100 and 200, validation (2024) 600.
- The validation row predicts from 100, 200: median 150, q10 110, q90 190.
- The time test rows predict from 100, 200, 600: median 200 (the mean would be
  300), q10 100 + 0.2 * 100 = 120, q90 200 + 0.8 * 400 = 520.
The Saturday 999 and the 09:00 500 don't match.

Intersection 2 (location test, Major Arterial / Local) has no history:
- N thru 08:00 Tue falls back to similar intersections, the same road classes:
  intersection 3's training 40 and 60 and intersection 5's validation 80 ->
  median 60, q10 44, q90 76. Intersection 4 (Major Arterial / Collector, 1000)
  is not similar.
- E left 08:00 Tue matches no similar intersection's E left; it falls back to
  road_class_group arterial, left, 08:00, any approach and day: intersection
  3's W 10 (Tue) and 4's S 30 (Sat) -> 20, q10 12, q90 28.

Intersection 5's validation row predicts from training only: intersection 3's
40 and 60 -> 50, q10 42, q90 58 (its own 80 would make it 60).

Leak bait, each of which would change an answer above if used: a time test row
at intersection 1 (10000), a location test row at intersection 2 (5000) and an
unused post-cut-off row at intersection 101 outside the Study Area (7000), all
N thru 08:00 on a Tuesday.
"""

from datetime import date
from pathlib import Path

import duckdb
import pytest
import yaml

from traffic_sim.cli import main
from traffic_sim.historical_average import historical_average
from traffic_sim.split import Split

ART, MINOR, LOCAL = "Major Arterial", "Minor Arterial", "Local"
COLL = "Collector"

# count_date, intersection, in_study_area, hour, approach, movement,
# highest_road_class, lowest_road_class, volume
ROWS = [
    # intersection 1: training history
    ("2019-05-07", 1, True, 8, "N", "thru", ART, MINOR, 100),
    ("2020-05-05", 1, True, 8, "N", "thru", ART, MINOR, 200),
    ("2019-05-11", 1, True, 8, "N", "thru", ART, MINOR, 999),  # Saturday
    ("2019-05-07", 1, True, 9, "N", "thru", ART, MINOR, 500),  # 09:00
    # intersection 1: validation (refit history) and time test (leak bait)
    ("2024-05-07", 1, True, 8, "N", "thru", ART, MINOR, 600),
    ("2025-05-06", 1, True, 8, "N", "thru", ART, MINOR, 160),
    ("2025-06-03", 1, True, 8, "N", "thru", ART, MINOR, 10000),
    # intersection 1: equal history, where floating-point interpolation puts
    # quantile_cont's 10th percentile a hair above its median
    ("2019-05-07", 1, True, 8, "S", "thru", ART, MINOR, 13),
    ("2020-05-05", 1, True, 8, "S", "thru", ART, MINOR, 13),
    ("2025-05-06", 1, True, 8, "S", "thru", ART, MINOR, 13),
    # intersection 2: location test
    ("2019-05-07", 2, True, 8, "N", "thru", ART, LOCAL, 5000),
    ("2019-05-07", 2, True, 8, "E", "left", ART, LOCAL, 25),
    # intersection 3: similar to 2, training
    ("2019-05-07", 3, True, 8, "N", "thru", ART, LOCAL, 40),
    ("2020-05-05", 3, True, 8, "N", "thru", ART, LOCAL, 60),
    ("2019-05-07", 3, True, 8, "W", "left", ART, LOCAL, 10),
    # intersection 4: arterial, not similar to 2, training
    ("2019-05-07", 4, True, 8, "N", "thru", ART, COLL, 1000),
    ("2019-05-11", 4, True, 8, "S", "left", ART, COLL, 30),
    # intersection 5: similar to 2, validation by location
    ("2019-05-07", 5, True, 8, "N", "thru", ART, LOCAL, 80),
    # intersection 101: outside the Study Area, after the cut-off (unused)
    ("2025-05-06", 101, False, 8, "N", "thru", ART, LOCAL, 7000),
]

SPLIT = Split(
    seed=1,
    location_share=0.25,
    cut_off=date(2025, 1, 1),
    validation_share=0.1,
    validation_cut_off=date(2024, 1, 1),
    drawn=date(2026, 12, 4),
    provenance=[],
    location_test_ids=[2],
    validation_ids=[5],
)


@pytest.fixture()
def paths(tmp_path: Path) -> tuple[Path, Path]:
    examples, split_file = tmp_path / "examples.parquet", tmp_path / "split.yaml"
    con = duckdb.connect()
    con.execute("""CREATE TABLE e (count_date DATE, centreline_intersection_id
        BIGINT, in_study_area BOOLEAN, hour INTEGER, approach VARCHAR,
        movement VARCHAR, highest_road_class VARCHAR, lowest_road_class VARCHAR,
        volume BIGINT)""")
    con.executemany(f"INSERT INTO e VALUES ({', '.join('?' * 9)})", ROWS)
    con.execute(f"""COPY (SELECT row_number() OVER () AS count_id, *,
            CAST(isodow(count_date) AS INTEGER) AS day_of_week,
            isodow(count_date) <= 5 AND hour IN (7, 8, 9, 16, 17, 18) AS is_peak,
            'arterial' AS road_class_group,
            true AS is_signalized,
            1.0 AS years_since_last_count,
            count_date BETWEEN DATE '2020-03-17' AND DATE '2021-12-31'
                AS pandemic_period,
            [{{'dataset': 'tmc', 'download_date': DATE '2026-12-04'}}]
                AS provenance
        FROM e) TO '{examples}' (FORMAT parquet)""")
    split_file.write_text(SPLIT.model_dump_json())  # JSON is YAML
    return examples, split_file


def predictions(path: Path) -> dict[tuple, tuple]:
    rows = duckdb.connect().execute(f"""
        SELECT centreline_intersection_id, strftime(count_date, '%Y-%m-%d'),
            approach, test_set, round(q10, 6), round(q50, 6), round(q90, 6),
            fallback, model, volume
        FROM '{path}'""").fetchall()
    return {row[:3]: row[3:] for row in rows}


def run(paths: tuple[Path, Path], tmp_path: Path) -> dict[tuple, tuple]:
    out = tmp_path / "predictions.parquet"
    historical_average(*paths, out)
    return predictions(out)


def test_predicts_from_matching_history_at_the_intersection(paths, tmp_path):
    got = run(paths, tmp_path)
    # time test: training and validation history, median not mean
    assert got[(1, "2025-05-06", "N")] == (
        "time_test", 120, 200, 520, "intersection", "baseline", 160
    )  # fmt: skip
    # validation: training history only
    assert got[(1, "2024-05-07", "N")] == (
        "validation", 110, 150, 190, "intersection", "baseline", 600
    )  # fmt: skip


def test_falls_back_to_similar_intersections_then_road_class_group(paths, tmp_path):
    got = run(paths, tmp_path)
    assert got[(2, "2019-05-07", "N")] == (
        "location_test", 44, 60, 76, "similar_intersections", "baseline", 5000
    )  # fmt: skip
    assert got[(2, "2019-05-07", "E")] == (
        "location_test", 12, 20, 28, "road_class_group", "baseline", 25
    )  # fmt: skip
    assert got[(5, "2019-05-07", "N")] == (
        "validation", 42, 50, 58, "similar_intersections", "baseline", 80
    )  # fmt: skip


def test_no_test_set_or_post_cut_off_row_leaks_in(paths, tmp_path):
    got = run(paths, tmp_path)
    # each would differ if any leak bait row were in the history, or if a
    # validation row were in its own set's history
    assert got[(1, "2025-06-03", "N")][1:4] == (120, 200, 520)
    assert got[(2, "2019-05-07", "N")][1:4] == (44, 60, 76)
    assert got[(1, "2024-05-07", "N")][1:4] == (110, 150, 190)
    assert got[(5, "2019-05-07", "N")][1:4] == (42, 50, 58)


def test_band_holds_the_point_prediction(paths, tmp_path):
    out = tmp_path / "predictions.parquet"
    historical_average(*paths, out)
    bands = duckdb.connect().execute(f"SELECT q10, q50, q90 FROM '{out}'").fetchall()
    assert len(bands) == 7
    assert all(q10 <= q50 <= q90 for q10, q50, q90 in bands)


def write_config(tmp_path: Path, **fields) -> Path:
    config = tmp_path / "baseline.yaml"
    config.write_text(
        yaml.safe_dump({"name": "baseline", "model": "historical_average",
                        "seed": 0, "split": "split.yaml", **fields})
    )  # fmt: skip
    return config


def train_through_config(paths, tmp_path, **fields) -> Path:
    config = write_config(tmp_path, **fields)
    assert main(["train", str(config), "--examples", str(paths[0]),
                 "--out-dir", str(tmp_path / "out"),
                 "--mlflow-dir", str(tmp_path / "mlflow")]) == 0  # fmt: skip
    return tmp_path / "out" / "predictions.parquet"


def test_through_its_model_config_gives_the_same_predictions(paths, tmp_path):
    direct = tmp_path / "direct.parquet"
    historical_average(*paths, direct)
    assert predictions(train_through_config(paths, tmp_path)) == predictions(direct)


def test_excluding_the_pandemic_period_drops_it_from_history(paths, tmp_path):
    # The 2020-05-05 rows are in the pandemic period.
    got = predictions(train_through_config(paths, tmp_path,
                                           exclude_pandemic_period=True))  # fmt: skip
    # intersection 1's history 100 and 600 without the 2020 200: median 350
    assert got[(1, "2025-05-06", "N")][1:4] == (150, 350, 550)
    assert got[(1, "2024-05-07", "N")][1:4] == (100, 100, 100)
    # similar intersections' training history: 40 without intersection 3's 60
    assert got[(5, "2019-05-07", "N")][1:4] == (40, 40, 40)


def test_pandemic_end_sets_the_excluded_window(paths, tmp_path):
    plain = predictions(train_through_config(paths, tmp_path))
    # Ending the period before the 2020-05-05 rows excludes nothing.
    early = predictions(train_through_config(paths, tmp_path,
                                             exclude_pandemic_period=True,
                                             pandemic_end="2020-04-30"))  # fmt: skip
    assert early == plain


def test_every_validation_and_test_example_gets_a_prediction(paths, tmp_path):
    out = train_through_config(paths, tmp_path)
    got = predictions(out)
    assert sorted((key, row[0]) for key, row in got.items()) == [
        ((1, "2024-05-07", "N"), "validation"),
        ((1, "2025-05-06", "N"), "time_test"),
        ((1, "2025-05-06", "S"), "time_test"),
        ((1, "2025-06-03", "N"), "time_test"),
        ((2, "2019-05-07", "E"), "location_test"),
        ((2, "2019-05-07", "N"), "location_test"),
        ((5, "2019-05-07", "N"), "validation"),
    ]
    assert all(None not in row[1:4] for row in got.values())
    assert main(["evaluate", str(out)]) == 0
