-- Phase 2: scores computed by garmin_sync/scoring.py after every sync.
-- The whole table is recomputed each time, so changing a weight and running `make score`
-- rewrites history with the new formula.

CREATE TABLE daily_scores (
    date              date PRIMARY KEY,
    -- Recovery 0-100. NULL when there is not enough data (see recovery_method).
    recovery          integer,
    recovery_band     text,              -- green | yellow | red
    -- Which inputs were used: 'hrv+rhr+sleep', 'rhr+sleep', 'hrv+rhr', ... NULL when no score.
    recovery_method   text,
    -- Days of history the baselines were taken from: 30, or the wider fallback window.
    baseline_days     integer,
    z_hrv             double precision,  -- last night vs own baseline, in standard deviations
    z_rhr             double precision,  -- already inverted: positive = lower resting HR = better
    z_sleep           double precision,
    hrv_baseline      double precision,  -- baseline means, for "vs baseline" texts
    rhr_baseline      double precision,
    sleep_baseline_min double precision,
    -- Strain 0-21.
    strain            double precision,
    strain_load       double precision,  -- zone-weighted minutes + steps, before the log curve
    strain_method     text,              -- hr_zones | avg_hr | mixed | steps_only
    -- 7-day mean strain / 28-day mean strain.
    acwr              double precision,
    computed_at       timestamptz NOT NULL DEFAULT now()
);
