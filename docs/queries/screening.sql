-- Simulation Area screening (ADR-0014 section 1, issue #8).
-- Study Area full traffic signals that meet the selection rule's data conditions:
--   a TMC under the current layout, or a count flagged layout_assumed;
--   SIGNALSYSTEM = TransSuite (adaptive false).
-- The third condition, a layout OSM represents correctly, is checked by hand.
-- Run from the repo root after `traffic-sim build`; see docs/data-sources.md.
SELECT px, layout_assumed, latest_current_layout_count_date,
    centreline_intersection_id, control_mode
FROM 'data/marts/signals.parquet'
WHERE in_study_area
    -- full traffic signals; the Python definition is FULL_TRAFFIC_SIGNAL in
    -- python/src/traffic_sim/marts.py, keep the two in step
    AND coalesce(control_mode, '') NOT LIKE 'PA%'
    AND adaptive = false
    AND (latest_current_layout_count_date IS NOT NULL OR layout_assumed)
ORDER BY px;
