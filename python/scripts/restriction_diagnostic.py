"""Issue #30's restriction diagnostic (a diagnostic, not a feature).

Compares today's map with past counts: a movement banned by today's
OpenStreetMap turn restrictions (in the count's hour), or a wrong-way movement
by today's Centreline one-way codes, should count about zero. By count year it
reports how many example rows each covers and the share at zero and at 5
vehicles an hour or fewer. Rows far from zero in recent years point at changes
the layout history is missing, or at mapping errors.

A wrong-way movement enters from a side whose legs all flow away from the
intersection, or leaves by a side whose legs all flow into it (sides as the
examples use them, from each segment end's bearing).

Run from ``python/`` after ``traffic-sim examples``:
``uv run python scripts/restriction_diagnostic.py ../data ../data/marts/examples.parquet
../data/coverage/restriction_diagnostic.csv``. Prints the table by year and the
restricted movements with the most traffic since 2015.
"""

import sys
from pathlib import Path

import duckdb

from traffic_sim.examples import EXIT_SIDE
from traffic_sim.layout_history import load_layout_history
from traffic_sim.network_features import segment_ends
from traffic_sim.pipeline import LAYOUT_HISTORY_FILE, connect
from traffic_sim.staging import sql_string
from traffic_sim.turn_restrictions import restriction_tables

NEAR_ZERO = 5  # vehicles an hour


def main(data_dir: Path, examples: Path, out: Path) -> None:
    con: duckdb.DuckDBPyConnection
    with connect() as con:
        restriction_tables(
            con, data_dir / "staged", load_layout_history(LAYOUT_HISTORY_FILE)
        )
        path = data_dir / "staged" / "centreline_segments.parquet"
        segments = f"read_parquet({sql_string(path)})"
        ends = segment_ends(con, segments)  # noqa: F841 (read by DuckDB)
        con.execute(f"""
            CREATE TEMP TABLE legs AS
            WITH e AS (
                SELECT segment, a AS centreline_intersection_id, a_bearing AS bearing,
                    true AS is_from_end FROM ends
                UNION ALL
                SELECT segment, b, b_bearing, false FROM ends
            )
            SELECT e.centreline_intersection_id,
                'NESW'[CAST(round(e.bearing / 90) AS INTEGER) % 4 + 1] AS side,
                -- 1 runs from the segment's from end to its to end; -1 the reverse.
                bool_or(coalesce(s.oneway_dir_code, 0) = 0
                    OR (s.oneway_dir_code = 1) <> e.is_from_end) AS can_arrive,
                bool_or(coalesce(s.oneway_dir_code, 0) = 0
                    OR (s.oneway_dir_code = 1) = e.is_from_end) AS can_leave
            FROM e JOIN {segments} AS s ON s.centreline_segment_id = e.segment
            GROUP BY ALL
            """)
        con.execute(f"""
            CREATE TEMP TABLE checked AS
            WITH x AS (
                SELECT centreline_intersection_id, count_date, year, hour, approach,
                    movement, volume, {EXIT_SIDE} AS exit_side
                FROM read_parquet({sql_string(examples)})
            ),
            banned AS (
                SELECT DISTINCT x.*, m.osm_relation_id, m.rule
                FROM x
                JOIN restricted_movements AS m USING (centreline_intersection_id,
                    approach, movement)
                LEFT JOIN restriction_hours AS rh
                    ON rh.rule = m.rule AND rh.month = month(x.count_date)
                    AND rh.day_of_week = isodow(x.count_date) AND rh.hour = x.hour
                WHERE coalesce(rh.applies, m.rule IS NULL)
            ),
            wrong_way AS (
                SELECT x.*
                FROM x
                LEFT JOIN legs AS i ON i.centreline_intersection_id
                    = x.centreline_intersection_id AND i.side = x.approach
                LEFT JOIN legs AS o ON o.centreline_intersection_id
                    = x.centreline_intersection_id AND o.side = x.exit_side
                WHERE NOT i.can_arrive OR NOT o.can_leave
            )
            SELECT 'banned turn' AS diagnostic, centreline_intersection_id, count_date,
                year, hour, approach, movement, volume, osm_relation_id, rule
            FROM banned
            UNION ALL
            SELECT 'wrong way', centreline_intersection_id, count_date, year, hour,
                approach, movement, volume, NULL, NULL
            FROM wrong_way
            """)
        table = con.sql(f"""
            SELECT diagnostic, year, count(*) AS example_rows,
                round(avg((volume = 0)::INTEGER), 3) AS zero_share,
                round(avg((volume <= {NEAR_ZERO})::INTEGER), 3) AS near_zero_share,
                round(avg(volume), 1) AS mean_volume
            FROM checked GROUP BY ALL ORDER BY diagnostic, year
            """)
        out.parent.mkdir(parents=True, exist_ok=True)
        table.write_csv(str(out))
        print(table.df().to_string(index=False))
        print(f"\nwrote {out}\n\nbanned movements with the most traffic since 2015:")
        print(con.sql(f"""
            SELECT centreline_intersection_id, osm_relation_id, approach, movement,
                rule, count(DISTINCT count_date) AS counts,
                min(year) AS first_year, max(year) AS last_year,
                round(avg(volume), 1) AS mean_volume
            FROM checked
            WHERE diagnostic = 'banned turn' AND year >= 2015
            GROUP BY ALL HAVING avg(volume) > {NEAR_ZERO}
            ORDER BY mean_volume DESC LIMIT 20
            """).df().to_string(index=False))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
