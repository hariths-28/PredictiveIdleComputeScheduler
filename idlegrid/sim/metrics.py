"""Results of one simulated run, by the same definitions as the live analytics (PRD 10.2.7)."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

from idlegrid.common.models import AttemptStatus
from idlegrid.sim.engine import SimResult


@dataclass(frozen=True)
class RunMetrics:
    makespan_sec: float  # from the first job created to the last one finished
    useful_compute_sec: float  # active time of attempts that completed
    wasted_compute_sec: float  # active time of attempts that were migrated or lost
    goodput: float  # useful / (useful + wasted)
    preemptions: int  # owner came back to a laptop that was running our job
    migrations: int
    node_losses: int
    mean_queue_wait_sec: float  # from job created to its first start
    mean_jct_sec: float  # from job created to finished, over finished jobs
    harvest_ratio: float  # share of the available laptop time that we used
    completed_share: float  # below 1 if time ran out; makespan is then only a lower bound

    def as_dict(self) -> dict[str, float]:
        return asdict(self)


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else math.nan


def summarise(result: SimResult) -> RunMetrics:
    def active(*statuses: AttemptStatus) -> float:
        return sum(a.active_seconds for a in result.attempts if a.status in statuses)

    def count(status: AttemptStatus) -> int:
        return sum(a.status == status for a in result.attempts)

    finished = [j for j in result.jobs if j.finished_at is not None]
    all_done = len(finished) == result.n_jobs_submitted
    last = max(j.finished_at for j in finished) if all_done else result.ended_at
    useful = active(AttemptStatus.COMPLETED)
    wasted = active(AttemptStatus.MIGRATED, AttemptStatus.LOST)
    used = sum(a.active_seconds for a in result.attempts)
    return RunMetrics(
        makespan_sec=last - min(j.created_at for j in result.jobs),
        useful_compute_sec=useful,
        wasted_compute_sec=wasted,
        goodput=useful / (useful + wasted) if useful + wasted else math.nan,
        preemptions=sum(a.pause_count for a in result.attempts),
        migrations=count(AttemptStatus.MIGRATED),
        node_losses=count(AttemptStatus.LOST),
        mean_queue_wait_sec=_mean(
            [j.first_assigned_at - j.created_at for j in result.jobs if j.first_assigned_at is not None]
        ),
        mean_jct_sec=_mean([j.finished_at - j.created_at for j in finished]),
        harvest_ratio=used / result.available_sec if result.available_sec else math.nan,
        completed_share=len(finished) / result.n_jobs_submitted,
    )
