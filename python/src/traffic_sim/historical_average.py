"""The historical-average baseline Volume Model (issue #17), trained through its
Model Config (``configs/baseline.yaml``, issue #18).

Predicts every validation, location test and time test example from history
before the cut-off: validation examples from ``label_examples``'s ``training``
set only, test examples from ``training`` and ``validation`` (select on
validation, then refit before scoring the test sets). Test set rows are never
history. The point prediction ``q50`` is the median of the matching history and
``q10`` and ``q90`` its 10th and 90th percentiles (DuckDB ``quantile_cont``), so
q10 <= q50 <= q90 (the median, not the mean: Henry, 2026-12-08). With
``exclude_pandemic_period``, counts in the pandemic
period (from ``PANDEMIC_START`` to ``pandemic_end``) are not history; a level
left with no history falls through as usual.
The first level with any matching history wins, recorded in
``fallback``:

1. ``intersection``: same intersection, approach, movement and hour, weekday or
   weekend matched.
2. ``similar_intersections``: any intersection with the same road classes
   crossing (``road_class_group``, highest and lowest road class), same
   approach, movement, hour and weekday or weekend. Always the first level for
   the location test set, which has no history.
3. ``road_class_group``: same ``road_class_group``, movement and hour.

Writes one row per predicted example, the examples' columns plus ``model``
(the Model Config's name), ``test_set`` (the ``split_set``), ``q10``, ``q50``,
``q90`` and ``fallback``: the predictions table ``evaluate`` scores.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb

from traffic_sim.evaluate import QUANTILE_COLUMNS
from traffic_sim.model_config import PANDEMIC_END, PANDEMIC_START
from traffic_sim.split import (
    LOCATION_TEST,
    TIME_TEST,
    TRAINING,
    VALIDATION,
    label_examples,
    load_split,
    require_examples,
)
from traffic_sim.staging import sql_string

# ``pool`` keeps validation's history (training) apart from the test sets'
# (training and validation).
LEVELS = {
    "intersection": [
        "pool",
        "centreline_intersection_id",
        "approach",
        "movement",
        "hour",
        "is_weekend",
    ],
    "similar_intersections": [
        "pool",
        "road_class_group",
        "highest_road_class",
        "lowest_road_class",
        "approach",
        "movement",
        "hour",
        "is_weekend",
    ],
    "road_class_group": ["pool", "road_class_group", "movement", "hour"],
}


def historical_average(
    examples: Path,
    split_file: Path,
    out: Path,
    *,
    name: str = "baseline",
    exclude_pandemic_period: bool = False,
    pandemic_end: date = PANDEMIC_END,
) -> dict[str, int]:
    """Write the baseline's predictions table to ``out``.

    Returns the number of predictions from each fallback level (``none`` for
    examples no level matched). Raises BuildError if an input is missing.
    """
    require_examples(examples)
    split = load_split(split_file)
    con = duckdb.connect()
    label_examples(con, examples, split).create_view("labelled")
    q10, q50, q90 = QUANTILE_COLUMNS
    stats = {
        # least/greatest only undo floating-point interpolation noise (equal
        # values can give a 10th percentile a hair above the median)
        name: f"""SELECT {", ".join(keys)},
                least(quantile_cont(volume, 0.1), quantile_cont(volume, 0.5)) AS {q10},
                quantile_cont(volume, 0.5) AS {q50},
                greatest(quantile_cont(volume, 0.9), quantile_cont(volume, 0.5))
                    AS {q90}
            FROM history_before_cut_off GROUP BY ALL"""
        for name, keys in LEVELS.items()
    }
    joins = "\n".join(
        f"LEFT JOIN {name} USING ({', '.join(keys)})" for name, keys in LEVELS.items()
    )
    names = list(LEVELS)
    pandemic = (
        f"AND count_date NOT BETWEEN DATE '{PANDEMIC_START}' AND DATE '{pandemic_end}'"
    )

    def first(column: str) -> str:
        return f"coalesce({', '.join(f'{n}.{column}' for n in names)}) AS {column}"

    Path(out).parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"""
        COPY (
            WITH e AS (
                SELECT *, day_of_week >= 6 AS is_weekend,
                    CASE split_set WHEN '{VALIDATION}' THEN 'validation'
                        ELSE 'test' END AS pool
                FROM labelled
            ),
            -- both sets are before the cut-off by construction; checked again
            history AS (
                SELECT * REPLACE ('validation' AS pool) FROM e
                WHERE split_set = '{TRAINING}'
                UNION ALL
                SELECT * REPLACE ('test' AS pool) FROM e
                WHERE split_set IN ('{TRAINING}', '{VALIDATION}')
            ),
            history_before_cut_off AS (
                SELECT * FROM history WHERE count_date < DATE '{split.cut_off}'
                    {pandemic if exclude_pandemic_period else ""}
            ),
            {", ".join(f"{name} AS ({sql})" for name, sql in stats.items())}
            SELECT {sql_string(name)} AS model, e.split_set AS test_set,
                e.* EXCLUDE (split_set, is_weekend, pool),
                {", ".join(map(first, QUANTILE_COLUMNS))},
                CASE {" ".join(f"WHEN {n}.{q50} IS NOT NULL THEN '{n}'" for n in names)}
                    ELSE 'none' END AS fallback
            FROM e
            {joins}
            WHERE e.split_set IN ('{VALIDATION}', '{LOCATION_TEST}', '{TIME_TEST}')
            ORDER BY count_id, hour, approach, movement
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    return dict(
        con.execute(f"""SELECT fallback, count(*) FROM read_parquet({sql_string(out)})
            GROUP BY ALL ORDER BY ALL""").fetchall()
    )
