"""Features for the idle-time predictor (PRD 10.4.5).

Training and live serving both call `compute_features`, so a feature can never mean one thing while
training and another while serving.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np

from idlegrid.oracle.availability import elapsed_idle
from idlegrid.oracle.history import DAY_SEC, HistoryView, NodeHistory, NodeMeta, fleet_durations

HOUR_SEC = 3600.0
# How long the laptop has been idle already, in groups: 0-5, 5-15, 15-30, 30-60, 60-120, 120+ minutes.
ELAPSED_BUCKETS_SEC = (0.0, 300.0, 900.0, 1800.0, 3600.0, 7200.0)
MIN_SESSIONS = 5  # fewer than this is too little to take a laptop's own statistics seriously

TIME_FEATURES = ("hour_sin", "hour_cos", "dow_sin", "dow_cos", "is_weekend")
CURRENT_FEATURES = (
    "log_elapsed_idle",
    "cpu_percent",
    "host_cpu_percent",
    "ram_percent",
    "on_ac",
    "battery_percent",
)
HISTORY_FEATURES = (
    "idle_frac_1h",
    "idle_frac_24h",
    "log_mean_session_same_hour_7d",
    "hist_q50_remaining_given_elapsed",
    "sessions_7d",
    "log_last_session_len",
)
META_FEATURES = ("os_windows", "os_darwin", "os_linux", "input_coarse")
FEATURES = TIME_FEATURES + CURRENT_FEATURES + HISTORY_FEATURES + META_FEATURES
# Groups that the ablation study removes one at a time (PRD 11.2).
FEATURE_GROUPS = {"time": TIME_FEATURES, "current": CURRENT_FEATURES, "history": HISTORY_FEATURES}


def elapsed_bucket(elapsed_sec: float | np.ndarray) -> np.ndarray:
    """Index of the elapsed-time bucket: 0 for under 5 minutes, 5 for over 2 hours."""
    return np.searchsorted(ELAPSED_BUCKETS_SEC, elapsed_sec, side="right") - 1


def local_time(t: float, tz_offset_min: float) -> tuple[float, int]:
    """(hour of day as a decimal, weekday with Monday = 0) on the laptop's own clock."""
    local = t + tz_offset_min * 60.0
    return (local % DAY_SEC) / HOUR_SEC, int(local // DAY_SEC + 3) % 7  # 1 Jan 1970 was a Thursday


def _median_remaining(durations: np.ndarray, elapsed_sec: float) -> float:
    """Of the past sessions that lasted at least this long, how much longer did the median one last?"""
    bucket_start = ELAPSED_BUCKETS_SEC[int(elapsed_bucket(elapsed_sec))]
    longer = durations[durations > bucket_start]
    return float(np.median(longer)) - bucket_start if len(longer) else np.nan


def compute_features(
    node: NodeMeta,
    view: HistoryView,
    available_since: float,
    fleet: Iterable[NodeHistory] = (),
) -> dict[str, float]:
    """Describe a laptop at time `view.t`, given that it has been idle since `available_since`.

    NaN means "no such history yet"; the models handle it as its own case. `fleet` is used only while
    the laptop has fewer than MIN_SESSIONS sessions of its own.
    """
    t = view.t
    hour, weekday = local_time(t, view.latest("tz_offset_min"))
    elapsed = elapsed_idle(available_since, t)

    starts, durations = view.completed_sessions()
    tz_sec = view.latest("tz_offset_min") * 60.0
    hours_apart = np.abs(((starts + tz_sec) % DAY_SEC) / HOUR_SEC - hour)
    near_this_hour = np.minimum(hours_apart, 24.0 - hours_apart) <= 1.0  # 23:30 is close to 00:15
    typical = durations if len(durations) >= MIN_SESSIONS else fleet_durations(fleet, t)

    return {
        "hour_sin": np.sin(2 * np.pi * hour / 24),
        "hour_cos": np.cos(2 * np.pi * hour / 24),
        "dow_sin": np.sin(2 * np.pi * weekday / 7),
        "dow_cos": np.cos(2 * np.pi * weekday / 7),
        "is_weekend": float(weekday >= 5),
        "log_elapsed_idle": np.log1p(elapsed),
        "cpu_percent": view.latest("cpu_percent"),
        "host_cpu_percent": view.latest("host_cpu_percent"),
        "ram_percent": view.latest("ram_percent"),
        "on_ac": view.latest("on_ac"),
        "battery_percent": view.latest("battery_percent"),
        "idle_frac_1h": view.idle_fraction(t - HOUR_SEC, t),
        "idle_frac_24h": view.idle_fraction(t - DAY_SEC, t),
        "log_mean_session_same_hour_7d": (
            np.log1p(durations[near_this_hour].mean()) if near_this_hour.any() else np.nan
        ),
        "hist_q50_remaining_given_elapsed": _median_remaining(typical, elapsed),
        "sessions_7d": float(len(durations)),
        "log_last_session_len": np.log1p(durations[-1]) if len(durations) else np.nan,
        "os_windows": float(node.os == "windows"),
        "os_darwin": float(node.os == "darwin"),
        "os_linux": float(node.os == "linux"),
        "input_coarse": float(node.input_precision == "COARSE"),
    }


def feature_row(
    history: NodeHistory, t: float, available_since: float, fleet: Iterable[NodeHistory] = ()
) -> dict[str, float | str]:
    """The features plus the plain columns that the baselines group by."""
    view = history.until(t)
    hour, weekday = local_time(t, view.latest("tz_offset_min"))
    return {
        "node_id": history.meta.node_id,
        "elapsed_sec": elapsed_idle(available_since, t),
        "hour_of_week": weekday * 24 + int(hour),
        **compute_features(history.meta, view, available_since, fleet),
    }
