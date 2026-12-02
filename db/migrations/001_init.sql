-- Phase 1 schema. Columns exist only for fields the probe confirmed (2026-12-02).
-- Everything else stays in raw and can be promoted to a column later without refetching.

CREATE TABLE daily_health (
    date                 date PRIMARY KEY,
    -- /usersummary-service/v2/dailysummaries
    resting_hr           integer,
    stress_avg           integer,
    body_battery_high    integer,
    body_battery_low     integer,
    body_battery_charged integer,
    body_battery_drained integer,
    steps                integer,
    active_kcal          integer,
    -- /hrv-service/hrv/daily
    hrv_overnight_avg    integer,
    hrv_weekly_avg       integer,
    hrv_baseline_low     integer,   -- Garmin's "balanced" range, lower bound
    hrv_baseline_high    integer,   -- Garmin's "balanced" range, upper bound
    hrv_status           text,
    -- /sleep-service/sleep/dailySleepSummariesByDate (date = the morning you woke up)
    sleep_duration_min   integer,
    sleep_deep_min       integer,
    sleep_light_min      integer,
    sleep_rem_min        integer,
    sleep_awake_min      integer,
    sleep_score          integer,
    -- {"daily_summary": {...}, "hrv": {...}, "sleep": {...}} exactly as Garmin returned them
    raw                  jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at           timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE activities (
    activity_id     bigint PRIMARY KEY,
    start_time      timestamptz NOT NULL,
    name            text,
    type            text,
    duration_s      double precision,
    distance_m      double precision,
    avg_hr          double precision,
    max_hr          double precision,
    kcal            double precision,
    -- {"z1": seconds, ..., "z5": seconds}. Garmin training load is NOT in the Personal API.
    hr_zone_seconds jsonb,
    raw             jsonb NOT NULL,
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX activities_start_time_idx ON activities (start_time);

CREATE TABLE sync_state (
    key   text PRIMARY KEY,
    value text NOT NULL
);
