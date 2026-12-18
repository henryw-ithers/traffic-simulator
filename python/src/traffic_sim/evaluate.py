"""Volume Model evaluation: ``traffic-sim evaluate`` (issue #15).

Reads a predictions table (Parquet, one row per test example) and writes a tidy
metrics table (Parquet) per model, test set and slice.

Predictions table contract (any number of models and test sets):

- ``model`` (text): the model that made the prediction, e.g. ``baseline``.
- ``test_set`` (text): the held-out test set, e.g. ``location`` or ``time``.
- ``volume`` (number): the label, counted vehicles in the hour.
- ``q10``, ``q50``, ``q90`` (number): the 10th, 50th and 90th percentile
  predictions, in vehicles per hour. ``q50`` is the point prediction.
- ``never_counted`` (boolean): the intersection had no earlier count.
- ``road_class_group`` (text): e.g. ``arterial`` or ``local``.
- ``years_since_last_count`` (number): null when never counted. Sliced as
  ``never counted`` whenever ``never_counted`` is true.
- ``is_peak`` (boolean): the hour is an AM or PM peak hour.
- ``is_signalized`` (boolean): the intersection has a full traffic signal on a
  signal system (from the examples).
- ``counted_before`` (boolean, optional): the model saw an earlier count at
  the intersection, so its band is the ``counted before`` calibration group's
  (issue #50). Without it, ``COUNTED_BEFORE`` decides.

Metrics table: ``model``, ``test_set``, ``slice``, ``slice_value``, ``n``,
``mae`` (vehicles per hour), ``geh_under_5_share`` and ``band_coverage`` (share
of rows with q10 <= volume <= q90). Slice ``all`` (value ``all``) is the whole
test set. Slice ``headline`` (D6 on #13) is signalized intersections at
peak hours: its ``true`` value is the headline number. Slice
``calibration_group`` is ``counted before`` or ``never counted``. With
``--filled COLUMNS`` (spec #40, user story 46), slice ``filled: <columns>`` is
``all filled`` or ``any blank``, by the examples' columns the predictions table
carries, whether or not the model uses them, so two runs on the same examples
are compared on the same rows. The test
sets are Study Area only, so it needs no Study Area flag. GEH =
sqrt(2(m - c)^2 / (m + c)) on hourly flows, taken as 0 when m + c = 0.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import duckdb

from traffic_sim.raw import BuildError
from traffic_sim.staging import sql_string

QUANTILE_COLUMNS = ["q10", "q50", "q90"]

PREDICTION_COLUMNS = [
    "model",
    "test_set",
    "volume",
    *QUANTILE_COLUMNS,
    "never_counted",
    "road_class_group",
    "years_since_last_count",
    "is_peak",
    "is_signalized",
]

# slice name -> SQL for its value (text). Years buckets are half-open: [0, 3) ...
SLICES = {
    "all": "'all'",
    "never_counted": "never_counted::VARCHAR",
    "road_class_group": "road_class_group",
    "years_since_last_count": """CASE
        -- the model saw no history at a never_counted intersection, whatever
        -- earlier counts the examples record
        WHEN never_counted OR years_since_last_count IS NULL THEN 'never counted'
        WHEN years_since_last_count < 3 THEN '0-3'
        WHEN years_since_last_count < 6 THEN '3-6'
        WHEN years_since_last_count < 11 THEN '6-11'
        ELSE '11+' END""",
    "peak": "is_peak::VARCHAR",
    "headline": "(is_signalized AND is_peak)::VARCHAR",
    "calibration_group": """CASE WHEN counted_before THEN 'counted before'
        ELSE 'never counted' END""",
}

COUNTED_BEFORE = "NOT never_counted AND years_since_last_count IS NOT NULL"
"""SQL: the row's calibration group (issue #50), true where the intersection
had an earlier count the model could see. Right for the test sets and for
``predict``; a LightGBM run also takes out its selection rows at intersections
whose history it blanked, and writes the ``counted_before`` column."""

# a negative prediction is a flow of 0 for GEH
GEH_UNDER_5 = """CASE WHEN greatest(q50, 0) + volume = 0 THEN 0
    ELSE sqrt(2 * (greatest(q50, 0) - volume) ^ 2 / (greatest(q50, 0) + volume))
    END < 5"""
"""SQL: the row's GEH (q50 against volume) is under 5."""


def evaluate(predictions: Path, out: Path, filled: Sequence[str] = ()) -> None:
    """Write the metrics table for ``predictions`` to ``out``, with a slice by
    whether the ``filled`` columns, if any are named, are all filled.

    Raises BuildError if the predictions table is missing or lacks a column.
    """
    if not Path(predictions).is_file():
        raise BuildError(f"no predictions table at {predictions}")
    source = f"read_parquet({sql_string(predictions)})"
    con = duckdb.connect()
    present = set(con.sql(f"SELECT * FROM {source}").columns)
    for column in [*PREDICTION_COLUMNS, *filled]:
        if column not in present:
            raise BuildError(f"{predictions} is missing column {column}")
    slices = dict(SLICES)
    all_filled = "true"
    if filled:
        blank = " OR ".join(f'"{column}" IS NULL' for column in filled)
        all_filled = f"NOT ({blank})"
        slices[f"filled: {', '.join(filled)}"] = (
            "CASE WHEN all_filled THEN 'all filled' ELSE 'any blank' END"
        )
    sliced = " UNION ALL ".join(
        f"SELECT *, {sql_string(name)} AS slice, {value} AS slice_value FROM scored"
        for name, value in slices.items()
    )
    counted_before = "counted_before" if "counted_before" in present else COUNTED_BEFORE
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"""
        COPY (
            WITH scored AS (
                SELECT
                    model, test_set, never_counted, road_class_group,
                    years_since_last_count, is_peak, is_signalized,
                    {counted_before} AS counted_before,
                    {all_filled} AS all_filled,
                    abs(q50 - volume) AS error,
                    {GEH_UNDER_5} AS geh_under_5,
                    volume BETWEEN q10 AND q90 AS in_band
                FROM {source}
            )
            SELECT
                model, test_set, slice, slice_value,
                count(*) AS n,
                avg(error) AS mae,
                avg(geh_under_5::INTEGER) AS geh_under_5_share,
                avg(in_band::INTEGER) AS band_coverage
            FROM ({sliced})
            GROUP BY ALL
            ORDER BY ALL
        ) TO {sql_string(out)} (FORMAT parquet)
    """)
