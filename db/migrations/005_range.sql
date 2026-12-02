-- Driving-range sessions typed into Telegram: one row per club per session, holding the
-- averages the watch shows for that club. Garmin's API does not expose these metrics.
CREATE TABLE range_entries (
    id                  bigserial PRIMARY KEY,
    ts                  timestamptz NOT NULL DEFAULT now(),
    batch               bigint NOT NULL,       -- rows saved from the same message share a batch
    session_date        date NOT NULL,
    club                text NOT NULL,         -- driver, 3w, hybrid, 7i, pw, ... (see range.py)
    shots               integer,
    hand_speed          numeric(5,1),          -- peak hand speed, in the unit the watch shows
    hand_speed_unit     text,
    backswing_clock     numeric(4,2),          -- backswing length as a clock position: 10:30 -> 10.5
    wrist_top_deg       numeric(5,1),          -- lead-wrist rotation at the top of the backswing
    wrist_impact_deg    numeric(5,1),          -- lead-wrist rotation at impact
    plane_backswing_deg numeric(5,1),          -- hand-path angle to the ground, backswing
    plane_downswing_deg numeric(5,1),          -- same, downswing
    plane_transition_deg numeric(5,1),         -- transition angle between the two
    tempo_ratio         numeric(4,2),          -- backswing time : downswing time, 3.0 means 3.0:1
    backswing_s         numeric(4,2),
    downswing_s         numeric(4,2),
    notes               text,
    source_text         text
);
CREATE INDEX range_entries_date_idx ON range_entries (session_date);
CREATE SEQUENCE range_batch_seq;
