"""When each laptop was available, and what the predictor would have said at the time."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from idlegrid.common.models import IdlePrediction
from idlegrid.oracle.availability import Session
from idlegrid.oracle.features import feature_row
from idlegrid.oracle.history import NodeHistory
from idlegrid.oracle.models import MAX_PREDICTION_SEC

REFRESH_SEC = 30.0  # the Dispatcher asks for new predictions this often, and so do we
RAM_AVAILABLE_MB = 8192.0  # the usage log has RAM in percent only, so assume the same for every laptop


@dataclass(frozen=True)
class NodeTrace:
    """One laptop's recorded availability."""

    node_id: str
    sessions: tuple[Session, ...]
    perf_score: float = 1.0
    input_precision: str = "PRECISE"
    ram_available_mb: float = RAM_AVAILABLE_MB


def build_traces(histories: Mapping[str, NodeHistory]) -> dict[str, NodeTrace]:
    return {
        node_id: NodeTrace(node_id, tuple(h.sessions), h.meta.perf_score, h.meta.input_precision)
        for node_id, h in histories.items()
    }


def _prediction(
    node_id: str, made_at: float, elapsed: float, q: np.ndarray | list[float], version: str
) -> IdlePrediction:
    return IdlePrediction(
        node_id=node_id,
        made_at=made_at,
        elapsed_idle_sec=elapsed,
        q10_sec=q[0],
        q20_sec=q[1],
        q50_sec=q[2],
        method="model",
        model_version=version,
    )


class PredictionTable:
    """Predictions made every 30 s inside every session, computed in advance.

    A scheduler that looks at time t gets the newest one made at or before t, exactly like the
    Dispatcher with its 30 s cache. Computing them all at once is about a hundred times faster than
    asking the model during the simulation.
    """

    def __init__(self, version: str):
        self.version = version
        self._quantiles: dict[tuple[str, float], np.ndarray] = {}  # (laptop, session start) -> n x 3

    def lookup(self, session: Session, now: float) -> IdlePrediction:
        quantiles = self._quantiles[(session.node_id, session.start)]
        step = min(int((now - session.start) // REFRESH_SEC), len(quantiles) - 1)
        elapsed = step * REFRESH_SEC
        return _prediction(
            session.node_id, session.start + elapsed, elapsed, quantiles[step].tolist(), self.version
        )


def feature_grid(histories: Mapping[str, NodeHistory], start: float, end: float) -> pd.DataFrame:
    """One row of features per 30 s of every session that touches [start, end)."""
    fleet = list(histories.values())
    rows = []
    for history in fleet:
        for session in history.sessions:
            if session.end <= start or session.start >= end:
                continue
            for t in np.arange(session.start, session.end, REFRESH_SEC):
                rows.append({"session": session.start, **feature_row(history, t, session.start, fleet)})
    if not rows:
        raise ValueError("no laptop was available in the simulated period")
    return pd.DataFrame(rows)


def build_prediction_table(name: str, model: Any, grid: pd.DataFrame) -> PredictionTable:
    table = PredictionTable(name)
    quantiles = model.predict(grid)
    for key, positions in grid.groupby(["node_id", "session"]).indices.items():
        table._quantiles[key] = quantiles[positions]
    return table


class PerfectPredictions:
    """Knows the future: every quantile is the true remaining time. An upper reference, not a method."""

    def lookup(self, session: Session, now: float) -> IdlePrediction:
        remaining = min(max(0.0, session.end - now), MAX_PREDICTION_SEC)
        return _prediction(session.node_id, now, now - session.start, [remaining] * 3, "perfect")


class NoPredictions:
    """For the reactive policies, which do not look at predictions."""

    def lookup(self, session: Session, now: float) -> None:
        return None
