"""Scheduling policies: which queued job goes to which idle laptop (PRD 10.3.9 and Appendix F.4).

The Dispatcher and the offline simulator run this same code, so it must stay pure: no database,
no web framework, no clock. Everything a policy needs comes in through `assign()`.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from idlegrid.common.models import IdlePrediction, InputDetection

RAM_RESERVE_MB = 1024  # always left free for the laptop's owner
SAFETY_FACTOR = 1.1
SAFETY_BUFFER_SEC = 60.0
MIN_PERF_SCORE = 0.1


@dataclass(frozen=True)
class SchedJob:
    job_id: str
    priority: int
    queued_at: float
    est_runtime_sec: float  # on the reference laptop (perf_score = 1.0)
    ram_required_mb: int
    kind: str


@dataclass(frozen=True)
class SchedNode:
    node_id: str
    perf_score: float
    elapsed_idle_sec: float
    ram_available_mb: float
    input_precision: str


@dataclass(frozen=True)
class Assignment:
    job_id: str
    node_id: str
    required_sec: float
    q20_sec: float | None
    q50_sec: float | None


Predictions = Mapping[str, IdlePrediction | None]


class Policy(Protocol):
    name: str

    def assign(
        self, jobs: Sequence[SchedJob], nodes: Sequence[SchedNode], predictions: Predictions, now: float
    ) -> list[Assignment]: ...


def required_sec(
    job: SchedJob,
    node: SchedNode,
    safety_factor: float = SAFETY_FACTOR,
    safety_buffer_sec: float = SAFETY_BUFFER_SEC,
) -> float:
    """How long the laptop must stay idle for this job to finish on it, with a safety margin."""
    return job.est_runtime_sec / max(node.perf_score, MIN_PERF_SCORE) * safety_factor + safety_buffer_sec


def usable_prediction(predictions: Predictions, node_id: str) -> IdlePrediction | None:
    prediction = predictions.get(node_id)
    return prediction if prediction is not None and prediction.method != "none" else None


class _BasePolicy:
    """The rules every policy shares. Subclasses only decide `choose()`."""

    name = "base"

    def __init__(
        self,
        safety_factor: float = SAFETY_FACTOR,
        safety_buffer_sec: float = SAFETY_BUFFER_SEC,
        prefer_precise: bool = True,
    ):
        self.safety_factor = safety_factor
        self.safety_buffer_sec = safety_buffer_sec
        self.prefer_precise = prefer_precise

    def choose(
        self, job: SchedJob, candidates: list[SchedNode], predictions: Predictions, now: float
    ) -> SchedNode | None:
        """Pick one of the candidates (never empty), or None to leave the job queued."""
        raise NotImplementedError

    def required(self, job: SchedJob, node: SchedNode) -> float:
        return required_sec(job, node, self.safety_factor, self.safety_buffer_sec)

    def assign(
        self, jobs: Sequence[SchedJob], nodes: Sequence[SchedNode], predictions: Predictions, now: float
    ) -> list[Assignment]:
        free = sorted(nodes, key=lambda n: n.node_id)
        plan: list[Assignment] = []
        for job in sorted(jobs, key=lambda j: (-j.priority, j.queued_at, j.job_id)):
            candidates = [n for n in free if n.ram_available_mb - RAM_RESERVE_MB >= job.ram_required_mb]
            if self.prefer_precise:
                precise = [n for n in candidates if n.input_precision == InputDetection.PRECISE.value]
                candidates = precise or candidates
            node = self.choose(job, candidates, predictions, now) if candidates else None
            if node is None:
                continue  # stays queued; a smaller or shorter job behind it may still fit
            prediction = usable_prediction(predictions, node.node_id)
            plan.append(
                Assignment(
                    job_id=job.job_id,
                    node_id=node.node_id,
                    required_sec=self.required(job, node),
                    q20_sec=prediction.q20_sec if prediction else None,
                    q50_sec=prediction.q50_sec if prediction else None,
                )
            )
            free.remove(node)
        return plan


class FifoAnyIdle(_BasePolicy):
    """Naive baseline: the first free laptop by node ID."""

    name = "fifo_any"

    def choose(self, job, candidates, predictions, now):
        return candidates[0]


class RandomIdle(_BasePolicy):
    """Baseline: any free laptop, at random but repeatable through the seed."""

    name = "random"

    def __init__(self, seed: int = 42, **kwargs):
        super().__init__(**kwargs)
        self._random = random.Random(seed)

    def choose(self, job, candidates, predictions, now):
        return self._random.choice(candidates)


class ReactiveLongestIdle(_BasePolicy):
    """Strong baseline: a laptop that has been idle longest will probably stay idle."""

    name = "reactive_longest_idle"

    def choose(self, job, candidates, predictions, now):
        return max(candidates, key=lambda n: n.elapsed_idle_sec)


class Predictive(_BasePolicy):
    """Uses the predicted remaining idle time: best fit, so long idle windows are kept for long jobs."""

    name = "predictive"

    def __init__(self, quantile: str = "q20", starvation_after_sec: float = 900.0, **kwargs):
        super().__init__(**kwargs)
        if quantile not in ("q10", "q20", "q50"):
            raise ValueError(f"unknown quantile {quantile!r}")
        self.quantile = quantile
        self.starvation_after_sec = starvation_after_sec

    def _window(self, node: SchedNode, predictions: Predictions, quantile: str) -> float:
        """Predicted remaining idle seconds. Without a prediction, assume it lasts as long again."""
        prediction = usable_prediction(predictions, node.node_id)
        return getattr(prediction, f"{quantile}_sec") if prediction else node.elapsed_idle_sec

    def choose(self, job, candidates, predictions, now):
        def spare(node: SchedNode) -> float:
            return self._window(node, predictions, self.quantile) - self.required(job, node)

        fits = [n for n in candidates if spare(n) >= 0]
        if fits:
            return min(fits, key=lambda n: (spare(n), -n.perf_score))
        if now - job.queued_at > self.starvation_after_sec:
            # Nothing fits and the job has waited long enough: take the best odds.
            return max(candidates, key=lambda n: self._window(n, predictions, "q50") / self.required(job, n))
        return None


POLICIES: dict[str, Callable[..., Policy]] = {
    policy.name: policy for policy in (FifoAnyIdle, RandomIdle, ReactiveLongestIdle, Predictive)
}


def make_policy(name: str, **options) -> Policy:
    if name not in POLICIES:
        raise ValueError(f"unknown policy {name!r}; choose one of {', '.join(sorted(POLICIES))}")
    return POLICIES[name](**options)
