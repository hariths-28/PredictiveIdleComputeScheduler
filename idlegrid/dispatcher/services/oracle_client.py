"""Keeps recent idle-time predictions in memory (PRD 10.3.10).

Heartbeats only ever read the cache. The scheduler thread refreshes it, so a slow model can never
slow down a heartbeat.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Protocol

from sqlalchemy import Engine

from idlegrid.common.models import IdlePrediction
from idlegrid.dispatcher.config import OracleConfig

logger = logging.getLogger("idlegrid.dispatcher.oracle")


class Oracle(Protocol):
    def predict_many(self, node_ids: Sequence[str], now: float) -> dict[str, IdlePrediction]: ...
    def reload(self) -> str: ...


class OracleClient:
    def __init__(self, oracle: Oracle | None, refresh_sec: float = 30.0):
        self.oracle = oracle
        self.refresh_sec = refresh_sec
        self._cache: dict[str, IdlePrediction] = {}
        self._refreshed_at = 0.0

    @classmethod
    def from_config(cls, engine: Engine, cfg: OracleConfig) -> OracleClient:
        """Without a usable predictor the grid still works: laptops are simply never IDLE_SAFE."""
        if not cfg.enabled:
            return cls(None, cfg.refresh_sec)
        try:
            from idlegrid.oracle.oracle import IdleOracle

            return cls(IdleOracle(engine, cfg.model_dir, cfg), cfg.refresh_sec)
        except Exception as e:
            logger.warning("No idle-time predictor, continuing without predictions: %s", e)
            return cls(None, cfg.refresh_sec)

    def cached(self, node_id: str) -> IdlePrediction | None:
        return self._cache.get(node_id)

    def due(self, node_ids: Sequence[str], now: float) -> bool:
        """Every refresh_sec, or at once when a laptop has just become idle."""
        if self.oracle is None:
            return False
        return now - self._refreshed_at >= self.refresh_sec or not self._cache.keys() >= set(node_ids)

    def refresh(self, node_ids: Sequence[str], now: float) -> dict[str, IdlePrediction]:
        """Predicts for these laptops only; the others are not idle, so they have no prediction."""
        self._refreshed_at = now
        try:
            self._cache = dict(self.oracle.predict_many(node_ids, now))
        except Exception:
            logger.exception("Prediction failed; keeping the previous predictions")
            self._cache = {
                node_id: p.model_copy(update={"method": "stale"})
                for node_id, p in self._cache.items()
                if node_id in node_ids
            }
        return self._cache

    def reload(self) -> str | None:
        """Loads the newly activated model. Returns its version."""
        self._refreshed_at = 0.0
        return self.oracle.reload() if self.oracle else None
