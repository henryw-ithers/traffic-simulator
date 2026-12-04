"""The historical-average baseline Volume Model: ``traffic-sim train baseline``
(issue #17).

Predicts every validation, location test and time test example from training
examples only (``label_examples``'s ``training`` set, all before the cut-off).
The point prediction ``q50`` is the mean of the matching history and ``q10`` and
``q90`` its 10th and 90th percentiles (DuckDB ``quantile_cont``). The first level
with any matching history wins, recorded in ``fallback``:

1. ``intersection``: same intersection, approach, movement and hour, weekday or
   weekend matched.
2. ``similar_intersections``: any intersection with the same road classes
   crossing (``road_class_group``, highest and lowest road class), same
   approach, movement, hour and weekday or weekend. Always the first level for
   the location test set, which has no training rows.
3. ``road_class_group``: same ``road_class_group``, movement and hour.

Writes one row per predicted example, the examples' columns plus ``model``
(``baseline``), ``test_set`` (the ``split_set``), ``q10``, ``q50``, ``q90`` and
``fallback``: the predictions table ``evaluate`` scores. The ``mean`` can fall
outside the 10th to 90th band on skewed history.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from traffic_sim.raw import BuildError
from traffic_sim.split import label_examples, load_split
from traffic_sim.staging import sql_string

LEVELS = {
    "intersection": [
        "centreline_intersection_id",
        "approach",
        "movement",
        "hour",
        "is_weekend",
    ],
    "similar_intersections": [
        "road_class_group",
        "highest_road_class",
        "lowest_road_class",
        "approach",
        "movement",
        "hour",
        "is_weekend",
    ],
    "road_class_group": ["road_class_group", "movement", "hour"],
}


def historical_average(examples: Path, split_file: Path, out: Path) -> dict[str, int]:
    """Write the baseline's predictions table to ``out``.

    Returns the number of predictions from each fallback level (``none`` for
    examples no level matched). Raises BuildError if an input is missing.
    """
    if not Path(examples).is_file():
        raise BuildError(f"no examples table at {examples}; run traffic-sim examples")
    drawn = load_split(split_file)
    con = duckdb.connect()
    label_examples(con, examples, drawn).create_view("labelled")
    stats = {name: f"""SELECT {", ".join(keys)}, quantile_cont(volume, 0.1) AS q10,
                avg(volume) AS q50, quantile_cont(volume, 0.9) AS q90
            FROM history GROUP BY ALL""" for name, keys in LEVELS.items()}
    joins = "\n".join(
        f"LEFT JOIN {name} USING ({', '.join(keys)})" for name, keys in LEVELS.items()
    )
    names = list(LEVELS)

    def first(column: str) -> str:
        return f"coalesce({', '.join(f'{n}.{column}' for n in names)}) AS {column}"

    Path(out).parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"""
        COPY (
            WITH e AS (SELECT *, day_of_week >= 6 AS is_weekend FROM labelled),
            -- training is before the cut-off by construction; checked again here
            history AS (
                SELECT * FROM e WHERE split_set = 'training'
                    AND count_date < DATE '{drawn.cut_off}'
            ),
            {", ".join(f"{name} AS ({sql})" for name, sql in stats.items())}
            SELECT 'baseline' AS model, e.split_set AS test_set,
                e.* EXCLUDE (split_set, is_weekend),
                {first("q10")}, {first("q50")}, {first("q90")},
                CASE {" ".join(f"WHEN {n}.q50 IS NOT NULL THEN '{n}'" for n in names)}
                    ELSE 'none' END AS fallback
            FROM e
            {joins}
            WHERE e.split_set IN ('validation', 'location_test', 'time_test')
            ORDER BY count_id, hour, approach, movement
        ) TO {sql_string(out)} (FORMAT parquet)
        """)
    return dict(
        con.execute(f"""SELECT fallback, count(*) FROM read_parquet({sql_string(out)})
            GROUP BY ALL ORDER BY ALL""").fetchall()
    )
