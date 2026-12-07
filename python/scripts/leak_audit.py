"""Issue #20's leak audit of the point-in-time features on the real examples.

(a) No ``street_neighbour_volume`` or ``last_volume`` comes from a count dated
    on or after the example's date.
(b) None comes from a location test intersection, and no neighbour from a
    validation intersection (the lag's source is the example's own
    intersection, so the lag must be null at both).
(c) At predict time, rows at location test and validation intersections
    have every history column blank, through ``quantile_lightgbm.blank_history``.
    Validation's time half (training intersections after the validation
    cut-off) rehearses the time test and keeps history; it is reported only.

Prints each check and exits 1 if any fails. Run from ``python/`` after
``traffic-sim examples``:
``uv run python scripts/leak_audit.py ../data/examples/examples.parquet
configs/lightgbm.yaml``.
"""

import sys
from pathlib import Path

import duckdb

from traffic_sim.model_config import HISTORY_COLUMNS, load_model_config
from traffic_sim.quantile_lightgbm import blank_history
from traffic_sim.split import label_examples, load_split


def main(examples: Path, config_path: Path) -> int:
    config = load_model_config(config_path)
    drawn = load_split(config.split)
    con = duckdb.connect()
    label_examples(con, examples, drawn).create_view("examples")
    held_out = ", ".join(map(str, drawn.location_test_ids + drawn.validation_ids))
    location_test = ", ".join(map(str, drawn.location_test_ids))
    counts = {
        "(a) neighbour source on or after the example date": """
            street_neighbour_volume IS NOT NULL
            AND NOT street_neighbour_count_date < count_date""",
        "(a) neighbour value without a source date": """
            street_neighbour_volume IS NOT NULL
            AND street_neighbour_count_date IS NULL""",
        "(a) lag source on or after the example date": """
            last_volume IS NOT NULL AND NOT last_volume_count_date < count_date""",
        "(a) lag value without a source date": """
            last_volume IS NOT NULL AND last_volume_count_date IS NULL""",
        "(b) neighbour at a location test or validation intersection": f"""
            street_neighbour_volume IS NOT NULL
            AND street_neighbour_id IN ({held_out})""",
        "(b) lag at a location test or validation intersection": f"""
            last_volume IS NOT NULL
            AND centreline_intersection_id IN ({held_out})""",
        "(b) lag at a location test intersection (by split_set)": """
            last_volume IS NOT NULL AND split_set = 'location_test'""",
    }
    failed = False
    [(rows, neighbours, lags)] = con.sql("""SELECT count(*),
        count(street_neighbour_volume), count(last_volume) FROM examples""").fetchall()
    print(f"{rows} examples; {neighbours} with a neighbour, {lags} with a lag")
    for name, where in counts.items():
        [(n,)] = con.sql(f"SELECT count(*) FROM examples WHERE {where}").fetchall()
        failed |= n > 0
        print(f"{'FAIL' if n else 'pass'} {name}: {n} rows")
    [(n,)] = con.sql(f"""SELECT count(*) FROM examples
        WHERE street_neighbour_id IN ({location_test})""").fetchall()
    print(f"  of which a location test neighbour: {n} rows")

    history = [c for c in HISTORY_COLUMNS if c in config.features]
    frame = con.sql(f"""SELECT split_set, never_counted,
            centreline_intersection_id AS intersection, {", ".join(history)}
        FROM examples WHERE split_set <> 'unused'""").df()
    x = blank_history(frame[history].copy(), frame, config, set(drawn.validation_ids))
    at_validation = frame.intersection.isin(drawn.validation_ids)
    groups = {
        "location test": (frame.split_set == "location_test", True),
        "validation intersection": (at_validation, True),
        # Rehearses the time test, which keeps history: reported, not a check.
        "validation time half": (
            (frame.split_set == "validation") & ~at_validation,
            False,
        ),
    }
    for name, (rows, checked) in groups.items():
        before = int(frame.loc[rows, history].notna().any(axis=1).sum())
        left = int(x.loc[rows, history].notna().any(axis=1).sum())
        failed |= checked and left > 0
        verdict = ("FAIL" if left else "pass") if checked else "info"
        print(
            f"{verdict} (c) {name} rows with history at predict time: {left} of "
            f"{int(rows.sum())} (before blanking: {before})"
        )
    train = frame.split_set == "training"
    masked = x.loc[train, history].isna().all(axis=1) & frame.loc[
        train, history
    ].notna().any(axis=1)
    print(
        f"  training rows blanked by the mask: {int(masked.sum())} of "
        f"{int(train.sum())}"
    )
    print("FAILED" if failed else "all checks pass")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
