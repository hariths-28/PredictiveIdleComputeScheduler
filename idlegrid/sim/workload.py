"""The jobs we feed to the simulator (PRD 10.4.9). Same seed, same jobs."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

# Runtime classes in minutes on the reference laptop.
RUNTIME_CLASSES = {"short": (2.0, 5.0), "medium": (10.0, 20.0), "long": (30.0, 60.0)}


@dataclass(frozen=True)
class SimJob:
    job_id: str
    submit_at: float
    est_runtime_sec: float  # what the user says, on the reference laptop
    true_runtime_sec: float  # what it really takes there; the scheduler never sees this
    ram_required_mb: int = 1024
    kind: str = "SCRIPT"


@dataclass(frozen=True)
class Workload:
    name: str
    jobs: tuple[SimJob, ...]
    # HPO studies keep only this many trials in the system; the next is created when one completes.
    max_parallel: int | None = None


@dataclass(frozen=True)
class UniformRuntime:
    """Runtimes spread evenly over one of the runtime classes, or over a mix of them."""

    classes: tuple[str, ...]

    def sample(self, rng: np.random.Generator, n: int) -> np.ndarray:
        bounds = np.array([RUNTIME_CLASSES[c] for c in self.classes])
        low, high = bounds[rng.integers(len(bounds), size=n)].T
        return rng.uniform(low, high) * 60.0


@dataclass(frozen=True)
class LognormalRuntime:
    """Runtimes that follow measured ones. Use `fit_lognormal` on real HPO trials when we have them."""

    median_sec: float
    sigma: float

    def sample(self, rng: np.random.Generator, n: int) -> np.ndarray:
        return self.median_sec * rng.lognormal(0.0, self.sigma, size=n)


def fit_lognormal(runtimes_sec: Sequence[float]) -> LognormalRuntime:
    logs = np.log(np.asarray(runtimes_sec, dtype=float))
    return LognormalRuntime(median_sec=math.exp(logs.mean()), sigma=float(logs.std()))


RuntimeDist = UniformRuntime | LognormalRuntime


def _jobs(
    estimates: np.ndarray, submit_at: np.ndarray, noise: float, kind: str, rng: np.random.Generator
) -> tuple[SimJob, ...]:
    true = estimates * rng.lognormal(0.0, noise, size=len(estimates))
    return tuple(
        SimJob(f"job_{i:04d}", float(at), float(est), float(actual), kind=kind)
        for i, (at, est, actual) in enumerate(zip(submit_at, estimates, true, strict=True))
    )


def hpo_batch(
    n_trials: int, runtime: RuntimeDist, max_parallel: int, submit_at: float, seed: int, noise: float = 0.2
) -> Workload:
    """A tuning study: many trials, `max_parallel` at a time."""
    rng = np.random.default_rng(seed)
    jobs = _jobs(runtime.sample(rng, n_trials), np.full(n_trials, submit_at), noise, "HPO_TRIAL", rng)
    return Workload("hpo", jobs, max_parallel)


def poisson_jobs(
    rate_per_hour: float,
    runtime: RuntimeDist,
    duration_sec: float,
    submit_at: float,
    seed: int,
    noise: float = 0.2,
) -> Workload:
    """Independent jobs that arrive at random moments, on average `rate_per_hour`. At least one."""
    rng = np.random.default_rng(seed)
    n = max(1, int(rng.poisson(rate_per_hour * duration_sec / 3600.0)))
    arrivals = submit_at + np.sort(rng.uniform(0.0, duration_sec, size=n))
    return Workload("poisson", _jobs(runtime.sample(rng, n), arrivals, noise, "SCRIPT", rng))
