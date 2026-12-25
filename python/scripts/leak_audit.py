"""Issue #20's leak audit of the point-in-time features on the real examples,
with issue #33's area trends.

(a) No ``street_neighbour_volume``, ``refit_street_neighbour_volume``,
    ``last_volume``, ``area_trend`` or ``recent_area_trend`` comes from a count
    dated on or after the example's date.
    No ``next_signal_km`` comes from a signal activated on or after it (#34),
    no ``turn_banned`` or ``right_on_red_banned`` (#30) from a turn
    restriction known only on or after it, no ``turn_banned_via_slip_lane``
    or ``turn_banned_at_divided_road`` set where ``turn_banned`` isn't, and
    no turn graph feature (#32) from a graph with a restriction
    known only on or after it. No ``floor_space_500m_m2`` (#44) comes from a
    3D Massing snapshot published after the example's date, no
    ``businesses_500m`` (#43) from a later OpenStreetMap snapshot, no
    ``census_block_population`` or ``census_block_density`` (#45) from a census
    taken after it, no ``ttc_surface_trips`` (#46) from a later timetable, and
    no ``bike_facility`` (#47) but ``none`` from a bikeway installed or changed
    in its year or later. No midblock volume (#56) comes from a midblock count
    that ended on or after the example's date. Each other leg's neighbour (#57) meets
    the street neighbour's rules here and in (b). The weather (#48) is the count's
    own hour's in ``weather_hourly.parquet``, beside the examples.
(b) None comes from a location test intersection, and no neighbour from a
    validation or Confirmation Set intersection (except a validation one in
    the refit's), nor any area trend neighbour; ``area_trend`` and
    ``growth_adjusted_last_volume`` are null at location test intersections
    (the lag's source is the example's own
    intersection, so it must be null at location test intersections; at
    validation intersections selection blanks it, checked in (c)).
(c) At predict time, through ``quantile_lightgbm.blank_history``: in
    selection, rows at location test and validation intersections have every
    history column blank; in the refit that predicts the test sets, rows at
    location test intersections do. Validation's time half and time test rows
    (validation intersections included, which the refit learns from) keep
    history; they are reported only.
(d) No one-way value (issue #29), which comes from today's Centreline, on an
    example counted before a recorded layout change at its intersection.
(e) No lane value (issue #31), ``effective_lanes`` included (issue #37), from
    today's OpenStreetMap, on an example counted before a recorded layout
    change at its intersection.
(f) No network value from today's Centreline (the through routes, the turn
    graph's, ``expressway_ramp_km``; issue #37) on an example counted before a
    recorded layout change at its intersection.
(g) Every feature in the Model Config is listed in ``FEATURE_CHECKS``, with
    the checks above that cover it or why it has no dated source (issue #37),
    so a new feature can't go unaudited.

Prints each check and exits 1 if any fails. Run from ``python/`` after
``traffic-sim examples``:
``uv run python scripts/leak_audit.py ../data/marts/examples.parquet
configs/ablation/lightgbm_part2a_kept_sqrt.yaml`` (part 2a's final config).
"""

import sys
from pathlib import Path

import duckdb

from traffic_sim.examples.street_neighbours import OTHER_LEGS
from traffic_sim.model_config import HISTORY_COLUMNS, load_model_config
from traffic_sim.quantile_lightgbm import blank_history
from traffic_sim.raw import CENSUSES
from traffic_sim.split import (
    CONFIRMATION,
    LOCATION_TEST,
    TIME_TEST,
    TRAINING,
    UNUSED,
    VALIDATION,
    id_list,
    label_examples,
    load_split,
)

FROM_THE_COUNT = "from the count itself (its date, hour, approach, movement)"
TODAYS_MAP = (
    "today's Centreline, signals or intersection file; describes the current "
    "intersection (accepted in part 1, docs/data-sources.md)"
)
WEATHER = "(a) the weather of the count's own hour"
FEATURE_CHECKS = {
    "hour": FROM_THE_COUNT,
    "day_of_week": FROM_THE_COUNT,
    "month": FROM_THE_COUNT,
    "year": FROM_THE_COUNT,
    "is_peak": FROM_THE_COUNT,
    "is_holiday": FROM_THE_COUNT,
    "pandemic_period": FROM_THE_COUNT,
    "is_school_day": "from the count date and the committed school calendar",
    "approach": FROM_THE_COUNT,
    "movement": FROM_THE_COUNT,
    "highest_road_class": TODAYS_MAP,
    "lowest_road_class": TODAYS_MAP,
    "leg_count": TODAYS_MAP,
    "road_class_group": TODAYS_MAP,
    "signal_system": TODAYS_MAP,
    "control_mode": TODAYS_MAP,
    "is_signalized": TODAYS_MAP,
    "longitude": TODAYS_MAP,
    "latitude": TODAYS_MAP,
    "layout_history_known": "the committed layout history file",
    "years_since_last_count": "(c)",
    "street_neighbour_volume": "(a), (b)",
    "street_neighbour_km": "(a), (b): the same neighbour as its volume",
    **{
        f"{leg}_neighbour_{value}": "(a), (b): that leg's street neighbour (#57)"
        for leg in OTHER_LEGS
        for value in ("volume", "km")
    },
    "rapid_transit_km": "stations open on the count date (part 1)",
    "trip_generator_impact_500m": "places open on the count date (#42)",
    "trip_generator_impact_2km": "places open on the count date (#42)",
    "major_trip_generator_km": "places open on the count date (#42)",
    "last_volume": "(a), (b), (c)",
    "years_since_last_volume": "(a), (b), (c): the same count as last_volume",
    "area_trend": "(a), (b), (c)",
    "growth_adjusted_last_volume": "(b), (c); last_volume times area_trend",
    "recent_area_trend": "(a), (b)",
    "through_route_km": "(f)",
    "crossing_route_km": "(f)",
    "betweenness": "(f)",
    "approach_lanes": "(e)",
    "through_lanes": "(e)",
    "left_turn_lanes": "(e)",
    "right_turn_lanes": "(e)",
    "effective_lanes": "(e)",
    "approach_one_way": "(d)",
    "exit_one_way": "(d)",
    "turn_banned": "(a)",
    "turn_banned_via_slip_lane": "(a)",
    "turn_banned_at_divided_road": "(a)",
    "right_on_red_banned": "(a)",
    "onward_route_km": "(a) turn graph date, (f)",
    "movement_betweenness": "(a) turn graph date, (f)",
    "movement_betweenness_time": "(a) turn graph date, (f)",
    "expressway_ramp_km": "(f)",
    "next_signal_km": "(a)",
    "floor_space_500m_m2": "(a) massing snapshot date",
    "businesses_500m": "(a) OpenStreetMap snapshot date",
    "census_block_population": "(a) census day",
    "census_block_density": "(a) census day",
    "ttc_surface_trips": "(a) timetable date",
    "bike_facility": "(a) year its bikeway was installed or changed",
    "midblock_approach_volume": "(a) midblock count's last day",
    "midblock_approach_km": "(a): the same midblock count as its volume",
    "midblock_approach_years": "(a): the same midblock count as its volume",
    "midblock_exit_volume": "(a) midblock count's last day",
    "midblock_exit_km": "(a): the same midblock count as its volume",
    "midblock_exit_years": "(a): the same midblock count as its volume",
    "temperature_c": WEATHER,
    "rain_or_snow_falling": WEATHER,
    "rain_mm": WEATHER,
    "snow_on_ground_cm": WEATHER,
}
"""Every feature an example offers, with the checks that cover it or why it
has no dated source (g)."""
NETWORK_TODAY = [
    "through_route_km",
    "crossing_route_km",
    "betweenness",
    "onward_route_km",
    "movement_betweenness",
    "movement_betweenness_time",
    "expressway_ramp_km",
]
WEATHER_COLUMNS = [c for c, check in FEATURE_CHECKS.items() if check == WEATHER]
CENSUS_DAYS = ", ".join(f"({c.year}, DATE '{c.census_day}')" for c in CENSUSES)


def main(examples: Path, config_path: Path) -> int:
    # The hourly mart beside the examples records each count's layout tags.
    hourly = examples.parent / "turning_volumes_hourly.parquet"
    config = load_model_config(config_path)
    split = load_split(config.split)
    con = duckdb.connect()
    label_examples(con, examples, split).create_view("examples")
    confirmation = split.confirmation.ids if split.confirmation else []
    held_out = id_list(split.location_test_ids + split.validation_ids + confirmation)
    location_test = id_list(split.location_test_ids)
    refit_held_out = id_list(split.location_test_ids + confirmation)
    weather = examples.parent / "weather_hourly.parquet"
    hours = (
        f"read_parquet('{weather.as_posix()}')"
        if weather.is_file()
        else "(SELECT NULL::TIMESTAMP AS hour_start, * FROM examples WHERE false)"
    )
    counts = {
        "(a) neighbour source on or after the example date": """
            street_neighbour_volume IS NOT NULL
            AND NOT street_neighbour_count_date < count_date""",
        "(a) neighbour value without a source date": """
            street_neighbour_volume IS NOT NULL
            AND street_neighbour_count_date IS NULL""",
        "(a) refit neighbour source on or after the example date": """
            refit_street_neighbour_volume IS NOT NULL
            AND NOT refit_street_neighbour_count_date < count_date""",
        "(a) refit neighbour value without a source date": """
            refit_street_neighbour_volume IS NOT NULL
            AND refit_street_neighbour_count_date IS NULL""",
        "(a) lag source on or after the example date": """
            last_volume IS NOT NULL AND NOT last_volume_count_date < count_date""",
        "(a) lag value without a source date": """
            last_volume IS NOT NULL AND last_volume_count_date IS NULL""",
        # Issue #30: a turn restriction counts only once known before the count.
        "(a) turn restriction known on or after the example date": """
            turn_banned IS NOT NULL AND turn_restriction_id IS NOT NULL
            AND NOT turn_restriction_known_from < count_date""",
        "(a) banned turn without a source restriction": """
            turn_banned AND turn_restriction_id IS NULL""",
        "(a) on-red rule known on or after the example date": """
            right_on_red_banned IS NOT NULL
            AND right_on_red_restriction_id IS NOT NULL
            AND NOT right_on_red_restriction_known_from < count_date""",
        "(a) on-red rule without a source restriction": """
            right_on_red_banned AND right_on_red_restriction_id IS NULL""",
        # Both describe the ban's relation, so follow turn_banned.
        "(a) slip lane or divided road flag that doesn't follow turn_banned": """
            (turn_banned_via_slip_lane OR turn_banned_at_divided_road)
                IS DISTINCT FROM (turn_banned AND (turn_banned_via_slip_lane
                    OR turn_banned_at_divided_road))
            OR (turn_banned IS NULL) <> (turn_banned_via_slip_lane IS NULL)
            OR (turn_banned IS NULL) <> (turn_banned_at_divided_road IS NULL)""",
        # Issue #32: the turn graph holds only restrictions known before.
        "(a) turn graph with a restriction known on or after the example date": """
            turn_graph_known_from IS NOT NULL
            AND NOT turn_graph_known_from < count_date""",
        # Issue #46: the timetable is the newest dated on or before the count.
        "(a) TTC timetable dated after the example date": """
            ttc_timetable_date > count_date""",
        "(a) TTC trips without a timetable": """
            ttc_surface_trips IS NOT NULL AND ttc_timetable_date IS NULL""",
        "(a) next signal activated on or after the example date": """
            next_signal_km IS NOT NULL
            AND NOT next_signal_activated < count_date""",
        "(a) next signal without an activation date": """
            next_signal_km IS NOT NULL AND next_signal_activated IS NULL""",
        # Issue #44: the latest snapshot published on or before the count.
        "(a) massing snapshot published after the example date": """
            floor_space_500m_m2 IS NOT NULL
            AND NOT floor_space_snapshot_date <= count_date""",
        "(a) floor space without a snapshot date": """
            floor_space_500m_m2 IS NOT NULL AND floor_space_snapshot_date IS NULL""",
        # Issue #43: the latest January 1 snapshot on or before the count.
        "(a) businesses snapshot missing or after the example date": """
            businesses_500m IS NOT NULL
            AND NOT coalesce(businesses_snapshot_date <= count_date, false)""",
        # Issue #45: the latest census whose census day is on or before it.
        "(a) census day missing or after the example date": f"""
            coalesce(census_block_population, census_block_density) IS NOT NULL
            AND NOT EXISTS (SELECT 1 FROM (VALUES {CENSUS_DAYS}) AS c(y, census_day)
                WHERE c.y = census_year AND c.census_day <= count_date)""",
        # Issue #47: dated by year only, so a bikeway counts from the year after.
        "(a) bike facility of a bikeway not dated before the example's year": """
            bike_facility <> 'none'
            AND NOT coalesce(bike_facility_known_from < year, false)""",
        # Issue #56: only midblock counts that ended before the example's date.
        "(a) midblock count missing or ended on or after the example date": " OR ".join(
            f"""(coalesce(midblock_{leg}_volume, midblock_{leg}_km,
                    midblock_{leg}_years) IS NOT NULL
                AND NOT coalesce(midblock_{leg}_count_date < count_date, false))"""
            for leg in ("approach", "exit")
        ),
        # Issue #48: the weather the count saw, not another hour's.
        "(a) weather that isn't the example's own hour's": f"""
            coalesce({", ".join(f"{c}::VARCHAR" for c in WEATHER_COLUMNS)})
                IS NOT NULL
            AND NOT EXISTS (SELECT 1 FROM {hours} AS w
                WHERE w.hour_start = count_date + to_hours(hour) AND {" AND ".join(
                    f"(examples.{c} IS NULL OR examples.{c} = w.{c})"
                    for c in WEATHER_COLUMNS
                )})""",
        # Issue #57: each other leg's neighbour follows the street neighbour's
        # rules, its refit copy included.
        **{
            f"(a) {prefix}{leg} neighbour missing a source or from on or after"
            " the example date": f"""
            {prefix}{leg}_neighbour_volume IS NOT NULL
            AND NOT coalesce({prefix}{leg}_neighbour_count_date < count_date, false)"""
            for leg in OTHER_LEGS
            for prefix in ("", "refit_")
        },
        **{
            f"(b) {prefix}{leg} neighbour at a held-out intersection": f"""
            {prefix}{leg}_neighbour_volume IS NOT NULL
            AND {prefix}{leg}_neighbour_id IN ({ids})"""
            for leg in OTHER_LEGS
            for prefix, ids in (("", held_out), ("refit_", refit_held_out))
        },
        "(b) neighbour at a held-out or Confirmation Set intersection": f"""
            street_neighbour_volume IS NOT NULL
            AND street_neighbour_id IN ({held_out})""",
        "(b) refit neighbour at a location test or Confirmation Set intersection": (
            f"""refit_street_neighbour_volume IS NOT NULL
            AND refit_street_neighbour_id IN ({refit_held_out})"""
        ),
        "(b) lag at a location test intersection": f"""
            last_volume IS NOT NULL
            AND centreline_intersection_id IN ({location_test})""",
        "(b) lag at a location test intersection (by split_set)": f"""
            last_volume IS NOT NULL AND split_set = '{LOCATION_TEST}'""",
        "(d) one-way value before a layout change": f"""
            (approach_one_way IS NOT NULL OR exit_one_way IS NOT NULL)
            AND count_id IN (SELECT count_id FROM read_parquet('{hourly.as_posix()}')
                WHERE current_layout IS NOT DISTINCT FROM false)""",
        "(e) lane value before a layout change": f"""
            coalesce(approach_lanes, through_lanes, left_turn_lanes,
                right_turn_lanes, effective_lanes) IS NOT NULL
            AND count_id IN (SELECT count_id FROM read_parquet('{hourly.as_posix()}')
                WHERE current_layout IS NOT DISTINCT FROM false)""",
        "(f) network value from today's Centreline before a layout change": f"""
            coalesce({", ".join(NETWORK_TODAY)}) IS NOT NULL
            AND count_id IN (SELECT count_id FROM read_parquet('{hourly.as_posix()}')
                WHERE current_layout IS NOT DISTINCT FROM false)""",
    }
    for trend in ("area_trend", "recent_area_trend"):
        counts |= {
            f"(a) {trend} source on or after the example date": f"""
                {trend} IS NOT NULL AND NOT {trend}_source_date < count_date""",
            f"(a) {trend} value without a source date": f"""
                {trend} IS NOT NULL AND {trend}_source_date IS NULL""",
            f"(b) {trend} from a held-out or Confirmation Set intersection": f"""
                list_has_any({trend}_neighbour_ids, [{held_out}])""",
        }
    counts["(b) area trend or growth-adjusted lag at a location test intersection"] = (
        f"""(area_trend IS NOT NULL OR growth_adjusted_last_volume IS NOT NULL)
            AND centreline_intersection_id IN ({location_test})"""
    )
    failed = False
    unaudited = [f for f in config.features if f not in FEATURE_CHECKS]
    failed |= bool(unaudited)
    not_audited = f"; not: {', '.join(unaudited)}" if unaudited else ""
    print(
        f"{'FAIL' if unaudited else 'pass'} (g) every feature of {config.name} "
        f"is audited: {len(config.features) - len(unaudited)} of "
        f"{len(config.features)}{not_audited}"
    )
    for feature in config.features:
        print(f"  {feature}: {FEATURE_CHECKS.get(feature, 'NOT AUDITED')}")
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
        FROM examples WHERE split_set NOT IN ('{UNUSED}', '{CONFIRMATION}')""").df()
    at_validation = frame.intersection.isin(split.validation_ids)
    location_test = frame.split_set == LOCATION_TEST
    train = frame.split_set == TRAINING
    fit_sets = train | (frame.split_set == VALIDATION)
    stages = {
        # Selection predicts validation: its intersections must look unseen.
        "selection": (set(split.validation_ids), train, {
            "location test": (location_test, True),
            "validation intersection": (at_validation, True),
            # Rehearses the time test, which keeps history.
            "validation time half": (
                (frame.split_set == VALIDATION) & ~at_validation, False),
        }),
        # The refit on training and validation predicts the test sets.
        "refit": (set(), fit_sets, {
            "location test": (location_test, True),
            "time test at a validation intersection": (
                (frame.split_set == TIME_TEST) & at_validation, False),
            "time test": (frame.split_set == TIME_TEST, False),
        }),
    }  # fmt: skip
    for stage, (unseen_ids, fit_rows, groups) in stages.items():
        x = blank_history(frame[history].copy(), frame, config, unseen_ids, fit_rows)
        for name, (rows, checked) in groups.items():
            before = int(frame.loc[rows, history].notna().any(axis=1).sum())
            left = int(x.loc[rows, history].notna().any(axis=1).sum())
            failed |= checked and left > 0
            verdict = ("FAIL" if left else "pass") if checked else "info"
            print(
                f"{verdict} (c) {stage}: {name} rows with history at predict time: "
                f"{left} of {int(rows.sum())} (before blanking: {before})"
            )
        masked = x.loc[fit_rows, history].isna().all(axis=1) & frame.loc[
            fit_rows, history
        ].notna().any(axis=1)
        print(
            f"  {stage}: fit rows blanked by the mask: {int(masked.sum())} of "
            f"{int(fit_rows.sum())}"
        )
    print("FAILED" if failed else "all checks pass")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
