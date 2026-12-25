"""Load usage logs and turn them into training examples (PRD 10.4.5)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np
import pandas as pd

from idlegrid.oracle.features import feature_row, local_time
from idlegrid.oracle.history import DAY_SEC, NodeHistory, build_histories, columns_from_samples, is_labelled
from idlegrid.oracle.synthetic import APPENDIX_D_HEADER, default_node_ids, iter_node_usage

PREDICT_EVERY_SEC = 60.0
# Made-up speeds for the synthetic laptops, relative to the reference laptop.
SYNTHETIC_PERF_SCORES = (1.0, 1.3, 0.8, 1.6, 0.7)


# ───────────────────────── Reading usage data ─────────────────────────
def _columns_from_frame(frame: pd.DataFrame) -> dict[str, np.ndarray]:
    ts = pd.to_datetime(frame["ts_utc"], utc=True, format="ISO8601")
    numbers = {
        name: pd.to_numeric(frame[name]).to_numpy(dtype=float)
        for name in ("tz_offset_min", "cpu_percent", "host_cpu_percent", "ram_percent")
    }
    texts = {
        name: frame[name].to_numpy(dtype=object)
        for name in ("host_state", "input_precision", "input_method", "agent_version")
    }
    return {
        "ts": ((ts - pd.Timestamp(0, tz="UTC")) / pd.Timedelta(seconds=1)).to_numpy(dtype=float),
        "on_ac": pd.to_numeric(frame["on_ac_power"]).fillna(-1).to_numpy(dtype=float),
        "battery_percent": pd.to_numeric(frame["battery_percent"]).fillna(-1).to_numpy(dtype=float),
        "inactivity": pd.to_numeric(frame["user_inactivity_sec"]).to_numpy(dtype=float),
        **numbers,
        **texts,
    }


def load_usage(path: Path | str) -> dict[str, dict[str, np.ndarray]]:
    """Read Appendix D usage logs: one .csv or .parquet file, or a folder searched for .csv files.

    Other CSV files in the folder, such as pause_latency.csv, are skipped by their header.
    """
    path = Path(path)
    if path.suffix == ".parquet":
        frames = [pd.read_parquet(path)]
    else:
        files = sorted(path.rglob("*.csv")) if path.is_dir() else [path]
        frames = [
            pd.read_csv(f, keep_default_na=False, na_values=[""])
            for f in files
            if f.open(encoding="utf-8").readline().startswith(",".join(APPENDIX_D_HEADER))
        ]
    if not frames:
        raise FileNotFoundError(f"no usage logs with the Appendix D header in {path}")
    usage = pd.concat(frames, ignore_index=True)
    return {str(node_id): _columns_from_frame(frame) for node_id, frame in usage.groupby("node_id")}


def synthetic_histories(n_nodes: int, days: float, seed: int, end: float) -> dict[str, NodeHistory]:
    """Made-up laptops, for testing the pipeline. Never report results from these as findings."""
    node_ids = default_node_ids(n_nodes, seed)
    speeds = {n: SYNTHETIC_PERF_SCORES[i % len(SYNTHETIC_PERF_SCORES)] for i, n in enumerate(node_ids)}
    histories: dict[str, NodeHistory] = {}
    for samples in iter_node_usage(node_ids, days=days, seed=seed, end=end):
        histories |= build_histories({samples[0].node_id: columns_from_samples(samples)}, speeds)
    return histories


# ───────────────────────── Training examples ─────────────────────────
def prediction_points(
    histories: Mapping[str, NodeHistory], step_sec: float = PREDICT_EVERY_SEC
) -> pd.DataFrame:
    """One row per minute inside every completed idle session, with the true remaining time."""
    parts = []
    for node_id, history in histories.items():
        ts, tz = history.columns["ts"], history.columns["tz_offset_min"]
        for session in filter(is_labelled, history.sessions):
            t = np.arange(session.start, session.end, step_sec)
            offsets = tz[np.searchsorted(ts, t, side="right") - 1]
            local = [local_time(ti, oi) for ti, oi in zip(t, offsets, strict=True)]
            parts.append(
                pd.DataFrame(
                    {
                        "node_id": node_id,
                        "t": t,
                        "elapsed_sec": t - session.start,
                        "remaining_sec": session.end - t,
                        "hour": [int(hour) for hour, _ in local],
                        "hour_of_week": [weekday * 24 + int(hour) for hour, weekday in local],
                        "session_start": session.start,
                        "session_end": session.end,
                    }
                )
            )
    columns = "node_id t elapsed_sec remaining_sec hour hour_of_week session_start session_end".split()
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=columns)


def build_dataset(histories: Mapping[str, NodeHistory], step_sec: float = PREDICT_EVERY_SEC) -> pd.DataFrame:
    """`prediction_points` with the features of every row added."""
    points = prediction_points(histories, step_sec)
    fleet = list(histories.values())
    rows = [
        feature_row(histories[node_id], t, start, fleet)
        for node_id, t, start in zip(points["node_id"], points["t"], points["session_start"], strict=True)
    ]
    features = pd.DataFrame(rows).drop(columns=["node_id", "elapsed_sec", "hour_of_week"])
    return pd.concat([points, features], axis=1)


def session_weights(rows: pd.DataFrame) -> np.ndarray:
    """Weights that make every session count once, however many minutes it lasted."""
    sizes = rows.groupby(["node_id", "session_start"])["t"].transform("size")
    return (1.0 / sizes).to_numpy()


def default_boundaries(rows: pd.DataFrame, fractions: Sequence[float] = (0.70, 0.85)) -> tuple[float, float]:
    """Where training ends and testing starts: after 70% and 85% of the calendar days (midnight UTC)."""
    first_day = rows["t"].min() // DAY_SEC
    days = rows["session_end"].max() // DAY_SEC - first_day + 1
    train_end, val_end = ((first_day + round(days * f)) * DAY_SEC for f in fractions)
    return train_end, val_end


def split_by_time(
    rows: pd.DataFrame, train_end: float, val_end: float
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(train, validation, test), always oldest to newest and never shuffled.

    A session that crosses a boundary is left out: its label would tell the earlier part something
    about the later one.
    """
    start, end = rows["session_start"], rows["session_end"]
    return (
        rows[end <= train_end],
        rows[(start >= train_end) & (end <= val_end)],
        rows[start >= val_end],
    )
