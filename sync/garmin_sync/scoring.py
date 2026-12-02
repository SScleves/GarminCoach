"""Recovery, strain and load ratio. Pure functions: no database, no network.

All numbers that can be tuned are in ScoringConfig below. After changing one, run
`make score` to recompute every day with the new values.

RECOVERY (0-100)
    Three inputs, each compared with your own recent history (the baseline), never with
    population norms. Each becomes a z-score: how many standard deviations today is away
    from your baseline mean.

      z_hrv   = (last night's HRV - baseline mean) / baseline SD          weight 0.50
      z_rhr   = -(resting HR - baseline mean) / baseline SD               weight 0.25
                (inverted: a lower resting HR is better)
      z_sleep = 0.7 * z(sleep duration) + 0.3 * z(deep+REM share)         weight 0.25

    Each z is clamped to +-3 so one odd reading cannot dominate. The weighted sum goes
    through a logistic curve:

      recovery = 100 / (1 + exp(-k * z))        k = 1.2

    so an average day scores 50, a combined z of +0.6 reaches 67 (green) and -0.6 gives
    33 (red). Bands: green >= 67, yellow 34-66, red <= 33.

    Baseline: the 30 days before the day being scored (the day itself is excluded). An
    input needs at least 14 readings in that window. If the watch was not worn enough
    nights for that, the window widens to 90 days; `baseline_days` records which was used.
    With fewer than 14 readings in 90 days the input is treated as missing.

    Missing inputs: the remaining weights are rescaled to sum to 1 and `recovery_method`
    says which inputs were used (for example 'rhr+sleep' on a night without HRV). At least
    two inputs are needed; resting HR alone gives no score.

STRAIN (0-21)
    load   = sum over the day's activities of minutes in each HR zone * zone weight
             (z1=1, z2=2, z3=3, z4=4, z5=5)
           + 1.5 per 1000 steps taken outside recorded activities
    strain = min(21, 6.5 * ln(1 + load / 20))

    The log makes each extra point harder to earn, like Whoop. Calibration: a hard hour
    (10 min z1, 10 z2, 15 z3, 20 z4, 5 z5 -> load 180) gives 15.0; a 30-minute easy walk
    about 6; 10,000 steps and nothing else about 3.6; 21 needs a load near 490.

    If an activity has no zone data, its load is duration * the weight of the zone its
    average HR falls in (`strain_method` = 'avg_hr', or 'mixed' when the day has both kinds).

LOAD RATIO (ACWR)
    mean strain of the last 7 days / mean strain of the last 28 days, both including the
    day itself. Needs 4 days with data in the 7 and 14 in the 28. 0.8-1.3 is the usual
    "safe" range; above 1.5 means load is rising fast.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from statistics import fmean, pstdev
from typing import Any


@dataclass(frozen=True)
class ScoringConfig:
    # Recovery
    w_hrv: float = 0.50
    w_rhr: float = 0.25
    w_sleep: float = 0.25
    sleep_duration_share: float = 0.7   # rest of the sleep z comes from deep+REM share
    baseline_days: int = 30
    baseline_wide_days: int = 90        # used when the 30-day window has too few readings
    min_history: int = 14               # readings needed in the baseline window
    min_components: int = 2             # inputs needed for a recovery score
    z_clamp: float = 3.0
    logistic_k: float = 1.2
    green_min: int = 67
    red_max: int = 33
    # Strain
    zone_weights: dict[str, float] = field(
        default_factory=lambda: {"z1": 1, "z2": 2, "z3": 3, "z4": 4, "z5": 5})
    # Lower bound (bpm) of each zone, from Garmin's heart-rate-zone settings (max HR 180).
    # Only used for activities without zone data.
    zone_floors: tuple[int, ...] = (90, 108, 126, 144, 162)
    below_zone1_weight: float = 0.5
    steps_load_per_1000: float = 1.5
    strain_scale: float = 6.5
    strain_load_ref: float = 20.0
    strain_max: float = 21.0
    # Load ratio
    acute_days: int = 7
    chronic_days: int = 28
    acute_min_days: int = 4
    chronic_min_days: int = 14


DEFAULT = ScoringConfig()


# --------------------------------------------------------------------------- recovery

def _clamp(x: float, limit: float) -> float:
    return max(-limit, min(limit, x))


def _baseline(history: dict[date, float], day: date, cfg: ScoringConfig
              ) -> tuple[float, float, int] | None:
    """(mean, sd, window_days) from the days before `day`, or None with too little history."""
    for window in (cfg.baseline_days, cfg.baseline_wide_days):
        values = [v for d, v in history.items() if 0 < (day - d).days <= window]
        if len(values) >= cfg.min_history:
            mean = fmean(values)
            # Floor the SD at 3% of the mean so a very flat month cannot blow up the z-score.
            sd = max(pstdev(values), 0.03 * abs(mean), 1e-9)
            return mean, sd, window
    return None


def _z(value: float | None, history: dict[date, float], day: date, cfg: ScoringConfig
       ) -> tuple[float, float, int] | None:
    """(z, baseline_mean, window_days) or None."""
    if value is None:
        return None
    base = _baseline(history, day, cfg)
    if base is None:
        return None
    mean, sd, window = base
    return _clamp((value - mean) / sd, cfg.z_clamp), mean, window


def restorative_share(row: dict[str, Any]) -> float | None:
    """Deep + REM as a fraction of sleep time."""
    dur, deep, rem = row.get("sleep_duration_min"), row.get("sleep_deep_min"), row.get("sleep_rem_min")
    if not dur or deep is None or rem is None:
        return None
    return (deep + rem) / dur


def logistic_score(z: float, cfg: ScoringConfig = DEFAULT) -> int:
    return round(100 / (1 + math.exp(-cfg.logistic_k * z)))


def band(score: int | None, cfg: ScoringConfig = DEFAULT) -> str | None:
    if score is None:
        return None
    if score >= cfg.green_min:
        return "green"
    return "red" if score <= cfg.red_max else "yellow"


def recovery_for_day(day: date, row: dict[str, Any], series: dict[str, dict[date, float]],
                     cfg: ScoringConfig = DEFAULT) -> dict[str, Any]:
    """`series` maps hrv / rhr / sleep / share to {date: value} over all stored days."""
    out: dict[str, Any] = dict.fromkeys(
        ("recovery", "recovery_band", "recovery_method", "baseline_days", "z_hrv", "z_rhr",
         "z_sleep", "hrv_baseline", "rhr_baseline", "sleep_baseline_min"))
    windows: list[int] = []
    parts: list[tuple[str, float, float]] = []   # (name, weight, z)

    hrv = _z(row.get("hrv_overnight_avg"), series["hrv"], day, cfg)
    if hrv:
        out["z_hrv"], out["hrv_baseline"] = hrv[0], hrv[1]
        windows.append(hrv[2])
        parts.append(("hrv", cfg.w_hrv, hrv[0]))

    rhr = _z(row.get("resting_hr"), series["rhr"], day, cfg)
    if rhr:
        out["z_rhr"], out["rhr_baseline"] = -rhr[0], rhr[1]
        windows.append(rhr[2])
        parts.append(("rhr", cfg.w_rhr, -rhr[0]))

    dur = _z(row.get("sleep_duration_min"), series["sleep"], day, cfg)
    if dur:
        share = _z(restorative_share(row), series["share"], day, cfg)
        z_sleep = dur[0] if share is None else (
            cfg.sleep_duration_share * dur[0] + (1 - cfg.sleep_duration_share) * share[0])
        out["z_sleep"], out["sleep_baseline_min"] = z_sleep, dur[1]
        windows.append(dur[2])
        parts.append(("sleep", cfg.w_sleep, z_sleep))

    if len(parts) < cfg.min_components:
        return out
    total_weight = sum(w for _, w, _ in parts)
    combined = sum(w * z for _, w, z in parts) / total_weight
    out["recovery"] = logistic_score(combined, cfg)
    out["recovery_band"] = band(out["recovery"], cfg)
    out["recovery_method"] = "+".join(name for name, _, _ in parts)
    out["baseline_days"] = max(windows)
    return out


# ----------------------------------------------------------------------------- strain

def _zone_weight_for_hr(avg_hr: float, cfg: ScoringConfig) -> float:
    weight = cfg.below_zone1_weight
    for i, floor in enumerate(cfg.zone_floors, start=1):
        if avg_hr >= floor:
            weight = cfg.zone_weights[f"z{i}"]
    return weight


def activity_load(act: dict[str, Any], cfg: ScoringConfig = DEFAULT) -> tuple[float, str | None]:
    """(load, method) for one activity. method is None when nothing usable is there."""
    zones = act.get("hr_zone_seconds")
    if zones and any(v is not None for v in zones.values()):
        load = sum((zones.get(z) or 0) / 60 * w for z, w in cfg.zone_weights.items())
        return load, "hr_zones"
    if act.get("avg_hr") and act.get("duration_s"):
        return act["duration_s"] / 60 * _zone_weight_for_hr(act["avg_hr"], cfg), "avg_hr"
    return 0.0, None


def strain_from_load(load: float, cfg: ScoringConfig = DEFAULT) -> float:
    if load <= 0:
        return 0.0
    return round(min(cfg.strain_max, cfg.strain_scale * math.log(1 + load / cfg.strain_load_ref)), 1)


def strain_for_day(steps: int | None, acts: list[dict[str, Any]], cfg: ScoringConfig = DEFAULT
                   ) -> dict[str, Any]:
    """Strain is NULL only when the day has neither steps nor activities."""
    if steps is None and not acts:
        return {"strain": None, "strain_load": None, "strain_method": None}
    load = 0.0
    methods: set[str] = set()
    activity_steps = 0
    for act in acts:
        act_load, method = activity_load(act, cfg)
        load += act_load
        if method:
            methods.add(method)
        activity_steps += act.get("steps") or 0
    other_steps = max(0, (steps or 0) - activity_steps)
    load += other_steps / 1000 * cfg.steps_load_per_1000
    method = "steps_only" if not methods else "mixed" if len(methods) > 1 else methods.pop()
    return {"strain": strain_from_load(load, cfg), "strain_load": round(load, 1),
            "strain_method": method}


def acwr_for_day(day: date, strain: dict[date, float], cfg: ScoringConfig = DEFAULT) -> float | None:
    def window(days: int) -> list[float]:
        return [v for d, v in strain.items() if 0 <= (day - d).days < days]

    acute, chronic = window(cfg.acute_days), window(cfg.chronic_days)
    if len(acute) < cfg.acute_min_days or len(chronic) < cfg.chronic_min_days:
        return None
    chronic_mean = fmean(chronic)
    return round(fmean(acute) / chronic_mean, 2) if chronic_mean > 0 else None


# -------------------------------------------------------------------------------- all

def compute_all(days: list[dict[str, Any]], activities: list[dict[str, Any]],
                cfg: ScoringConfig = DEFAULT) -> list[dict[str, Any]]:
    """Scores for every day in `days`.

    days: daily_health rows as dicts (date, resting_hr, hrv_overnight_avg, sleep_*_min, steps).
    activities: dicts with local_date, hr_zone_seconds, avg_hr, duration_s, steps.
    """
    by_day: dict[date, list[dict[str, Any]]] = {}
    for act in activities:
        by_day.setdefault(act["local_date"], []).append(act)

    def series_of(getter) -> dict[date, float]:
        return {r["date"]: v for r in days if (v := getter(r)) is not None}

    series = {
        "hrv": series_of(lambda r: r.get("hrv_overnight_avg")),
        "rhr": series_of(lambda r: r.get("resting_hr")),
        "sleep": series_of(lambda r: r.get("sleep_duration_min")),
        "share": series_of(restorative_share),
    }

    # A day with activities but no daily_health row still gets a strain score.
    all_dates = sorted({r["date"] for r in days} | set(by_day))
    rows = {r["date"]: r for r in days}
    out: list[dict[str, Any]] = []
    for day in all_dates:
        row = rows.get(day, {})
        score = {"date": day}
        score.update(recovery_for_day(day, row, series, cfg))
        score.update(strain_for_day(row.get("steps"), by_day.get(day, []), cfg))
        out.append(score)

    strain = {s["date"]: s["strain"] for s in out if s["strain"] is not None}
    for s in out:
        s["acwr"] = acwr_for_day(s["date"], strain, cfg) if s["strain"] is not None else None
    return out

