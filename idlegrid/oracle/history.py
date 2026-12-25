"""What one laptop has done so far, and the only door through which features may look at it.

`NodeHistory` stores a laptop's usage samples as numpy arrays plus the idle sessions found in them.
Features never touch it directly. They ask for `history.until(t)`, a view that cannot return anything
later than t. That is how we guarantee the predictor never sees the future (PRD 10.4.5).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np

from idlegrid.common.models import UsageSample
from idlegrid.oracle.availability import EndReason, Session, is_available, sessionize

DAY_SEC = 86_400.0
# The live service keeps this many days per laptop, so offline features look back equally far.
LOOKBACK_SEC = 7 * DAY_SEC
# The end of another laptop's session is only certain after its next sample or a detected gap.
FLEET_DELAY_SEC = 60.0


class FutureDataError(RuntimeError):
    """A feature asked for data later than its prediction time."""


@dataclass(frozen=True)
class NodeMeta:
    """Facts about a laptop that do not change from one sample to the next."""

    node_id: str
    os: str = "unknown"  # windows | darwin | linux | unknown
    input_precision: str = "PRECISE"
    perf_score: float = 1.0  # speed relative to the reference laptop


def os_from_input_method(method: str) -> str:
    """The usage log has no OS column, but how input was read gives it away."""
    if method.startswith("win32"):
        return "windows"
    if method.startswith("macos"):
        return "darwin"
    if method.startswith(("x11", "gnome", "kde", "logind")):
        return "linux"
    return "unknown"


class _Row(NamedTuple):
    """The fields `sessionize` reads, without the cost of a full UsageSample."""

    node_id: str
    ts_utc: float
    user_inactivity_sec: float | None
    host_state: str
    on_ac_power: bool | None
    input_precision: str


# Numeric columns kept per sample. on_ac is 1, 0 or -1 (no battery or unknown).
NUMERIC = (
    "ts",
    "tz_offset_min",
    "cpu_percent",
    "host_cpu_percent",
    "ram_percent",
    "on_ac",
    "battery_percent",
)


def columns_from_samples(samples: Sequence[UsageSample]) -> dict[str, np.ndarray]:
    """Turn UsageSample objects into the column arrays `NodeHistory.append` takes."""

    def number(value: float | None, missing: float) -> float:
        return missing if value is None else float(value)

    return {
        "ts": np.array([s.ts_utc for s in samples], dtype=float),
        "tz_offset_min": np.array([s.tz_offset_min for s in samples], dtype=float),
        "cpu_percent": np.array([s.cpu_percent for s in samples], dtype=float),
        "host_cpu_percent": np.array([s.host_cpu_percent for s in samples], dtype=float),
        "ram_percent": np.array([s.ram_percent for s in samples], dtype=float),
        "on_ac": np.array([number(s.on_ac_power, -1.0) for s in samples], dtype=float),
        "battery_percent": np.array([number(s.battery_percent, -1.0) for s in samples], dtype=float),
        "inactivity": np.array([number(s.user_inactivity_sec, np.nan) for s in samples], dtype=float),
        "host_state": np.array([s.host_state.value for s in samples], dtype=object),
        "input_precision": np.array([s.input_precision.value for s in samples], dtype=object),
        "input_method": np.array([s.input_method for s in samples], dtype=object),
        "agent_version": np.array([s.agent_version for s in samples], dtype=object),
    }


class NodeHistory:
    """All known samples and idle sessions of one laptop, in time order."""

    def __init__(self, node_id: str, perf_score: float = 1.0, require_ac: bool = True):
        self.meta = NodeMeta(node_id=node_id, perf_score=perf_score)
        self.require_ac = require_ac
        self.columns: dict[str, np.ndarray] = {name: np.empty(0) for name in NUMERIC}
        self.available = np.empty(0, dtype=bool)
        self.is_synthetic = False
        self._closed: list[Session] = []  # sessions that later samples can no longer change
        self._tail: list[_Row] = []  # samples from the start of the last session onwards
        self._tail_sessions: list[Session] = []
        self._index_sessions()

    @classmethod
    def from_samples(cls, samples: Sequence[UsageSample], **options) -> NodeHistory:
        history = cls(samples[0].node_id, **options)
        history.append(columns_from_samples(samples))
        return history

    @property
    def sessions(self) -> list[Session]:
        return self._closed + self._tail_sessions

    def append(self, new: Mapping[str, np.ndarray]) -> None:
        """Add samples. Rows that are not newer than what we already have are skipped."""
        order = np.argsort(new["ts"], kind="stable")
        ts = new["ts"][order]
        last_ts = self.columns["ts"][-1] if len(self.columns["ts"]) else -np.inf
        keep = order[(ts > last_ts) & np.diff(ts, prepend=-np.inf).astype(bool)]
        if len(keep) == 0:
            return

        node_id = self.meta.node_id
        rows = [
            _Row(node_id, ts, None if inactivity != inactivity else inactivity, state, power, precision)
            for ts, inactivity, state, power, precision in zip(
                new["ts"][keep].tolist(),
                new["inactivity"][keep].tolist(),
                new["host_state"][keep],
                [None if ac < 0 else ac > 0 for ac in new["on_ac"][keep].tolist()],
                new["input_precision"][keep],
                strict=True,
            )
        ]
        for name in NUMERIC:
            self.columns[name] = np.concatenate([self.columns[name], new[name][keep].astype(float)])
        flags = np.array([is_available(row, self.require_ac) for row in rows], dtype=bool)
        self.available = np.concatenate([self.available, flags])

        self.is_synthetic |= any(str(v).startswith("synthetic") for v in set(new["agent_version"][keep]))
        self.meta = NodeMeta(
            node_id=node_id,
            os=os_from_input_method(new["input_method"][keep[-1]]),
            input_precision=new["input_precision"][keep[-1]],
            perf_score=self.meta.perf_score,
        )
        self._extend_sessions(rows)
        self._index_sessions()

    def _extend_sessions(self, rows: list[_Row]) -> None:
        """Only the last session can still change, so only samples from its start on are read again."""
        tail = self._tail + rows
        sessions = sessionize(tail, require_ac=self.require_ac)
        if sessions:
            self._closed += sessions[:-1]
            self._tail_sessions = sessions[-1:]
            available = [is_available(row, self.require_ac) for row in tail]
            first = next(i for i, row in enumerate(tail) if available[i] and row.ts_utc >= sessions[-1].start)
            # The sample just before decides where the session starts, unless there was a gap in between.
            if first > 0 and not available[first - 1]:
                first -= 1
            self._tail = tail[first:]
        else:
            self._tail = tail[-1:]

    def _index_sessions(self) -> None:
        self.session_start = np.array([s.start for s in self.sessions], dtype=float)
        self.session_end = np.array([s.end for s in self.sessions], dtype=float)
        self._available_so_far = np.concatenate([[0], np.cumsum(self.available)])

    def forget_before(self, ts: float) -> None:
        """Drop old samples and sessions, so a service that runs for months does not keep growing."""
        first = int(np.searchsorted(self.columns["ts"], ts))
        if first == 0:
            return
        self.columns = {name: values[first:] for name, values in self.columns.items()}
        self.available = self.available[first:]
        self._closed = [s for s in self._closed if s.end >= ts]
        self._index_sessions()

    def until(self, t: float) -> HistoryView:
        """Everything known about this laptop at time t, and nothing after it."""
        return HistoryView(self, t)


class HistoryView:
    """A `NodeHistory` cut off at time t."""

    def __init__(self, history: NodeHistory, t: float):
        self.t = t
        self._history = history
        self._n_samples = int(np.searchsorted(history.columns["ts"], t, side="right"))
        self._n_sessions = int(np.searchsorted(history.session_end, t, side="right"))

    def _check(self, t: float) -> None:
        if t > self.t:
            raise FutureDataError(f"asked for data at {t}, but this view ends at {self.t}")

    @property
    def n_samples(self) -> int:
        return self._n_samples

    @property
    def first_ts(self) -> float | None:
        return float(self._history.columns["ts"][0]) if self._n_samples else None

    def latest(self, column: str) -> float:
        """The newest value of a column at or before t."""
        if self._n_samples == 0:
            raise ValueError(f"{self._history.meta.node_id} has no samples up to {self.t}")
        return float(self._history.columns[column][self._n_samples - 1])

    def idle_fraction(self, start: float, end: float) -> float:
        """Share of the samples in (start, end] in which the laptop was available."""
        self._check(end)
        first, last = np.searchsorted(self._history.columns["ts"], [start, end], side="right")
        counts = self._history._available_so_far
        return float(counts[last] - counts[first]) / (last - first) if last > first else 0.0

    def completed_sessions(self, before: float | None = None) -> tuple[np.ndarray, np.ndarray]:
        """(start, duration) of the sessions that ended in the 7 days up to `before` (default t)."""
        end = self.t if before is None else before
        self._check(end)
        ends = self._history.session_end[: self._n_sessions]
        first, last = np.searchsorted(ends, [end - LOOKBACK_SEC, end], side="right")
        starts = self._history.session_start[first:last]
        return starts, ends[first:last] - starts


def build_histories(
    columns: Mapping[str, Mapping[str, np.ndarray]],
    perf_scores: Mapping[str, float] | None = None,
    require_ac: bool = True,
) -> dict[str, NodeHistory]:
    """One NodeHistory per laptop, from the columns that `dataset.load_usage` returns."""
    histories = {}
    for node_id in sorted(columns):
        history = NodeHistory(node_id, (perf_scores or {}).get(node_id, 1.0), require_ac)
        history.append(columns[node_id])
        histories[node_id] = history
    return histories


def fleet_durations(fleet: Iterable[NodeHistory], t: float) -> np.ndarray:
    """Lengths of all laptops' sessions that were certainly over at time t."""
    durations = [h.until(t).completed_sessions(before=t - FLEET_DELAY_SEC)[1] for h in fleet]
    return np.concatenate(durations) if durations else np.empty(0)


def is_labelled(session: Session) -> bool:
    """Sessions cut off by the end of the data have an unknown length and cannot be training labels."""
    return session.end_reason != EndReason.CENSORED
