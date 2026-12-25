"""The predictors we compare (PRD 10.4.6).

    B1  what usually happened after this much idle time, over all laptops
    B2  the same, but per laptop and hour of the week
    M1  gradient-boosted trees with quantile loss: the production model
    M2  random forest, the first prototype's model, kept as a comparison

Every predictor has `predict(rows)`, which returns one line per row with three numbers: q10, q20 and
q50 of the remaining idle seconds. "q20 = 600" means: with 80% confidence the laptop stays idle for at
least 10 more minutes.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from idlegrid.oracle.features import MIN_SESSIONS, elapsed_bucket

QUANTILES = (0.1, 0.2, 0.5)
QUANTILE_NAMES = ("q10", "q20", "q50")
MAX_PREDICTION_SEC = 24 * 3600.0


def tidy(quantiles: np.ndarray) -> np.ndarray:
    """Make sure q10 <= q20 <= q50 and that every value lies between 0 and 24 hours."""
    return np.clip(np.sort(quantiles, axis=1), 0.0, MAX_PREDICTION_SEC)


def lindy_quantiles(elapsed_sec: float) -> np.ndarray:
    """A guess for when there is no data at all: what has lasted long will probably last longer.

    It assumes P(at least r more seconds) = e / (e + r) after e idle seconds, so the median remaining
    time equals the elapsed time and q20 is a quarter of it.
    """
    return np.array([elapsed_sec * q / (1 - q) for q in QUANTILES])


class GlobalBaseline:
    """B1: quantiles of the remaining time, by how long the laptop has been idle already."""

    def fit(self, rows: pd.DataFrame) -> GlobalBaseline:
        buckets = elapsed_bucket(rows["elapsed_sec"].to_numpy())
        self.table = {
            int(bucket): np.quantile(group, QUANTILES)
            for bucket, group in rows["remaining_sec"].groupby(buckets)
        }
        return self

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        elapsed = rows["elapsed_sec"].to_numpy()
        found = [self.table.get(int(b)) for b in elapsed_bucket(elapsed)]
        guesses = [q if q is not None else lindy_quantiles(e) for q, e in zip(found, elapsed, strict=True)]
        return tidy(np.array(guesses).reshape(-1, len(QUANTILES)))


class NodeHourBaseline:
    """B2: like B1, but per laptop and hour of the week. Uses B1 where it has seen under 5 sessions."""

    def fit(self, rows: pd.DataFrame) -> NodeHourBaseline:
        self.fallback = GlobalBaseline().fit(rows)
        keys = [rows["node_id"], rows["hour_of_week"], elapsed_bucket(rows["elapsed_sec"].to_numpy())]
        self.table = {
            (node_id, int(hour), int(bucket)): np.quantile(cell["remaining_sec"], QUANTILES)
            for (node_id, hour, bucket), cell in rows.groupby(keys)
            if cell["session_start"].nunique() >= MIN_SESSIONS
        }
        return self

    def _keys(self, rows: pd.DataFrame) -> list[tuple[str, int, int]]:
        buckets = elapsed_bucket(rows["elapsed_sec"].to_numpy())
        return list(zip(rows["node_id"], rows["hour_of_week"].astype(int), buckets.tolist(), strict=True))

    def share_from_own_cell(self, rows: pd.DataFrame) -> float:
        """How often B2 has its own numbers to go on, instead of falling back to B1."""
        return float(np.mean([key in self.table for key in self._keys(rows)]))

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        result = self.fallback.predict(rows)
        for i, key in enumerate(self._keys(rows)):
            if key in self.table:
                result[i] = self.table[key]
        return tidy(result)


class _FeatureModel:
    """Shared by M1 and M2: which columns go in, and in what order."""

    def __init__(self, features: Sequence[str], node_ids: Sequence[str] = ()):
        self.features = list(features)
        self.node_ids = list(node_ids)  # one 0/1 column per laptop; empty in the "no-node" variant

    @property
    def feature_names(self) -> list[str]:
        return self.features + [f"node={n}" for n in self.node_ids]

    def matrix(self, rows: pd.DataFrame) -> np.ndarray:
        missing = [f for f in self.features if f not in rows]
        if missing:
            raise ValueError(f"missing features: {', '.join(missing)}")  # never guess a default
        nodes = [(rows["node_id"] == n).to_numpy(dtype=float) for n in self.node_ids]
        return np.column_stack([rows[self.features].to_numpy(dtype=float), *nodes])


class QuantileModel(_FeatureModel):
    """M1: one gradient-boosting model per quantile, trained on log1p(remaining seconds)."""

    def fit(
        self,
        train: pd.DataFrame,
        validation: pd.DataFrame,
        weights: np.ndarray | None = None,
        seed: int = 0,
    ) -> QuantileModel:
        from sklearn.ensemble import HistGradientBoostingRegressor

        x, y = self.matrix(train), np.log1p(train["remaining_sec"].to_numpy())
        x_val, y_val = self.matrix(validation), np.log1p(validation["remaining_sec"].to_numpy())
        self.models, self.offsets = [], []
        for q in QUANTILES:
            model = HistGradientBoostingRegressor(
                loss="quantile",
                quantile=q,
                learning_rate=0.05,
                max_iter=500,
                max_leaf_nodes=31,
                min_samples_leaf=40,
                early_stopping=True,
                n_iter_no_change=20,
                random_state=seed,
            )
            model.fit(x, y, sample_weight=weights, X_val=x_val, y_val=y_val)
            self.models.append(model)
            # Calibration: shift the prediction so that exactly a share q of the validation rows lies
            # below it. Without this, a model that fits the training weeks too well is overconfident.
            self.offsets.append(float(np.quantile(y_val - model.predict(x_val), q)))
        return self

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        x = self.matrix(rows)
        logs = [m.predict(x) + offset for m, offset in zip(self.models, self.offsets, strict=True)]
        return tidy(np.expm1(np.column_stack(logs)))


class ForestModel(_FeatureModel):
    """M2: predicts one typical value and has no notion of uncertainty, so all quantiles are equal."""

    def fit(self, train: pd.DataFrame, weights: np.ndarray | None = None, seed: int = 42) -> ForestModel:
        from sklearn.ensemble import RandomForestRegressor

        self.model = RandomForestRegressor(
            n_estimators=100, max_depth=12, min_samples_split=5, random_state=seed, n_jobs=-1
        )
        self.model.fit(self.matrix(train), np.log1p(train["remaining_sec"]), sample_weight=weights)
        return self

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        typical = np.expm1(self.model.predict(self.matrix(rows)))
        return tidy(np.column_stack([typical] * len(QUANTILES)))
