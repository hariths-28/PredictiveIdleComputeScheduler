"""The predictor as the Dispatcher uses it (PRD 10.4.8).

`IdleOracle.predict_many()` answers: for how much longer will each of these laptops stay idle? It
always answers, with the best method it has data for, and says which in `IdlePrediction.method`:

    model             the active trained model (M1)
    heuristic         no trained model: this laptop's own past sessions (B2)
    heuristic_global  laptop known for under 3 days: all laptops' past sessions (B1)
    none              the laptop is not idle, so all quantiles are 0
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import pandas as pd
from sqlalchemy import Engine

from idlegrid.common.models import IdlePrediction, SuitabilityResult, UsageSample
from idlegrid.oracle.dataset import prediction_points
from idlegrid.oracle.features import feature_row
from idlegrid.oracle.history import DAY_SEC, NodeHistory, columns_from_samples
from idlegrid.oracle.models import NodeHourBaseline, lindy_quantiles
from idlegrid.oracle.registry import ModelRegistry

logger = logging.getLogger(__name__)

MIN_DAYS_OF_DATA = 3.0
NEW_SAMPLES_EVERY_SEC = 60.0
HEURISTICS_EVERY_SEC = 600.0


@dataclass(frozen=True)
class OracleConfig:
    """The [oracle] section of dispatcher.toml (PRD Appendix E.1)."""

    enabled: bool = True
    refresh_sec: float = 30.0
    history_days: float = 7.0


class UsageSource(Protocol):
    """Where the oracle gets its data. The live one is the database; tests use a simple stand-in."""

    def recent(self, node_id: str, since: float) -> list[UsageSample]: ...

    def available_since(self) -> Mapping[str, float | None]:
        """For each laptop, since when it has been available, or None if it is in use."""
        ...


class DatabaseSource:
    def __init__(self, engine: Engine):
        self.engine = engine

    def recent(self, node_id: str, since: float) -> list[UsageSample]:
        from idlegrid.db.repositories import usage

        with self.engine.connect() as conn:
            return usage.recent(conn, node_id, since)

    def available_since(self) -> Mapping[str, float | None]:
        from idlegrid.db.repositories import nodes

        with self.engine.connect() as conn:
            return {node.node_id: node.available_since for node in nodes.list_all(conn)}


class IdleOracle:
    def __init__(
        self,
        engine: Engine | None,
        model_dir: Path | str,
        cfg: OracleConfig | None = None,
        source: UsageSource | None = None,
    ):
        if engine is None and source is None:
            raise ValueError("IdleOracle needs a database engine or a usage source")
        self.cfg = cfg or OracleConfig()
        self.registry = ModelRegistry(model_dir, engine)
        self.source: UsageSource = source or DatabaseSource(engine)
        self._histories: dict[str, NodeHistory] = {}
        self._checked_at: dict[str, float] = {}
        self._heuristics: NodeHourBaseline | None = None
        self._heuristics_at = float("-inf")
        self._artifact: dict[str, Any] | None = None
        self.reload()

    def reload(self) -> str:
        """Switch to the model that is active in the registry. Returns its id, or "heuristic"."""
        try:
            model_id = self.registry.active_id()
            self._artifact = self.registry.load(model_id) if model_id else None
        except Exception:
            # A broken model file must not stop scheduling. Say so loudly and use the heuristics.
            logger.exception("Could not load the active oracle model; using heuristics instead")
            self._artifact = None
        return self.model_version or "heuristic"

    @property
    def model_version(self) -> str | None:
        return self._artifact["model_id"] if self._artifact else None

    def predict(self, node_id: str, now: float | None = None) -> IdlePrediction:
        return self.predict_many([node_id], now)[node_id]

    def predict_many(self, node_ids: Sequence[str], now: float | None = None) -> dict[str, IdlePrediction]:
        now = time.time() if now is None else now
        idle_since = self.source.available_since()
        result: dict[str, IdlePrediction] = {}
        model_rows: list[dict] = []
        heuristic_rows: list[dict] = []

        for node_id in node_ids:
            since = idle_since.get(node_id)
            if since is None:
                result[node_id] = self._answer(node_id, now, 0.0, np.zeros(3), "none")
                continue
            history = self._updated_history(node_id, now)
            view = history.until(now)
            if view.n_samples == 0:
                elapsed = max(0.0, now - since)
                guess = lindy_quantiles(elapsed)
                result[node_id] = self._answer(node_id, now, elapsed, guess, "heuristic_global")
                continue
            row = feature_row(history, now, since, list(self._histories.values()))
            new_laptop = now - view.first_ts < MIN_DAYS_OF_DATA * DAY_SEC
            row["method"] = "heuristic_global" if new_laptop else "heuristic"
            (model_rows if self._artifact and not new_laptop else heuristic_rows).append(row)

        if model_rows:
            rows = pd.DataFrame(model_rows)
            quantiles = self._artifact["models"]["M1"].predict(rows)
            for row, q in zip(model_rows, quantiles, strict=True):
                result[row["node_id"]] = self._answer(row["node_id"], now, row["elapsed_sec"], q, "model")
        if heuristic_rows:
            baseline = self._current_heuristics(now)
            for row in heuristic_rows:
                model = baseline.fallback if row["method"] == "heuristic_global" else baseline
                q = model.predict(pd.DataFrame([row]))[0]
                result[row["node_id"]] = self._answer(
                    row["node_id"], now, row["elapsed_sec"], q, row["method"]
                )
        return result

    def evaluate_node_suitability(
        self,
        node_id: str,
        required_sec: float,
        now: float | None = None,
        quantile: str = "q20",
        safety_buffer_sec: float = 60.0,
    ) -> SuitabilityResult:
        """Would a job of `required_sec` probably finish on this laptop before its owner returns?"""
        predicted = getattr(self.predict(node_id, now), f"{quantile}_sec")
        needed = required_sec + safety_buffer_sec
        fits = predicted >= needed
        return SuitabilityResult(
            is_suitable=fits,
            required_sec=needed,
            predicted_sec=predicted,
            quantile=quantile,
            reason=f"predicted {predicted:.0f} s idle ({quantile}), "
            f"{'enough for' if fits else 'less than'} the {needed:.0f} s needed",
        )

    # ───────────────────────── Internals ─────────────────────────
    def _answer(
        self, node_id: str, now: float, elapsed: float, quantiles: np.ndarray, method: str
    ) -> IdlePrediction:
        q10, q20, q50 = (float(q) for q in quantiles)
        return IdlePrediction(
            node_id=node_id,
            made_at=now,
            elapsed_idle_sec=elapsed,
            q10_sec=q10,
            q20_sec=q20,
            q50_sec=q50,
            method=method,
            model_version=self.model_version if method == "model" else None,
        )

    def _updated_history(self, node_id: str, now: float) -> NodeHistory:
        """The laptop's last week of samples, topped up from the source at most once a minute."""
        history = self._histories.setdefault(node_id, NodeHistory(node_id))
        if now - self._checked_at.get(node_id, float("-inf")) >= NEW_SAMPLES_EVERY_SEC:
            known = history.columns["ts"]
            # One day more than the features look back, so sessions at the edge are complete.
            oldest = now - (self.cfg.history_days + 1) * DAY_SEC
            samples = self.source.recent(node_id, float(known[-1]) if len(known) else oldest)
            if samples:
                history.append(columns_from_samples(samples))
            history.forget_before(oldest)
            self._checked_at[node_id] = now
        return history

    def _current_heuristics(self, now: float) -> NodeHourBaseline:
        """B1 and B2: from the trained model file, or computed from the last week if there is none."""
        if self._artifact:
            return self._artifact["models"]["B2"]
        if self._heuristics is None or now - self._heuristics_at >= HEURISTICS_EVERY_SEC:
            self._heuristics = NodeHourBaseline().fit(prediction_points(self._histories))
            self._heuristics_at = now
        return self._heuristics


MLOracle = IdleOracle  # the prototype's name, kept so that old code still works
