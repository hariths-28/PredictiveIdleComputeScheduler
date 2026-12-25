"""The numbers in the paper, computed from the database (definitions: PRD 10.2.7).

The simulator computes the same metrics with the same definitions, so the two can be compared.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import Connection, text

from idlegrid.common.models import AttemptStatus, ExperimentSummary, JobStatus, UsageSample
from idlegrid.common.timeutil import to_db
from idlegrid.db.repositories import attempts, experiments, usage
from idlegrid.db.repositories.rows import AttemptRow, JobRow
from idlegrid.oracle.availability import SAMPLE_INTERVAL_SEC, sessionize


@dataclass(frozen=True)
class NodeAvailability:
    node_id: str
    logged_percent: float  # share of the window with samples
    available_percent: float  # share of the window the laptop could have worked
    available_sec: float
    sessions: int


@dataclass(frozen=True)
class DataQuality:
    expected_per_node: int
    received: dict[str, int]


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def summarise(
    run_id: str, jobs: list[JobRow], tries: list[AttemptRow], available_sec: float
) -> ExperimentSummary:
    """Pure arithmetic over a run's jobs and attempts."""
    useful = sum(a.active_seconds for a in tries if a.status == AttemptStatus.COMPLETED)
    wasted = sum(a.active_seconds for a in tries if a.status in (AttemptStatus.MIGRATED, AttemptStatus.LOST))
    finished = [j.completed_at for j in jobs if j.completed_at is not None]
    completed = [j for j in jobs if j.status == JobStatus.COMPLETED]
    created = {j.job_id: j.created_at for j in jobs}
    first_assigned = {a.job_id: a.assigned_at for a in tries if a.attempt_no == 1}
    return ExperimentSummary(
        run_id=run_id,
        jobs_total=len(jobs),
        jobs_completed=len(completed),
        makespan_sec=max(finished) - min(created.values()) if finished else None,
        useful_compute_sec=useful,
        wasted_compute_sec=wasted,
        goodput=useful / (useful + wasted) if useful + wasted else None,
        preemptions=sum(a.pause_count for a in tries),
        migrations=sum(a.status == AttemptStatus.MIGRATED for a in tries),
        node_losses=sum(a.status == AttemptStatus.LOST for a in tries),
        mean_queue_wait_sec=_mean([t - created[job_id] for job_id, t in first_assigned.items()]),
        mean_jct_sec=_mean([j.completed_at - j.created_at for j in completed]),
        harvest_ratio=sum(a.active_seconds for a in tries) / available_sec if available_sec else None,
    )


def experiment_summary(conn: Connection, run_id: str, now: float) -> ExperimentSummary:
    run = experiments.get(conn, run_id)
    if run is None:
        raise LookupError(f"no experiment run {run_id!r}")
    jobs = _jobs(conn, "experiment_run_id = :run_id", {"run_id": run_id})
    tries = attempts.list_for_jobs(conn, [job.job_id for job in jobs])
    window = availability_report(conn, run.started_at, run.finished_at or now)
    return summarise(run_id, jobs, tries, sum(node.available_sec for node in window))


def period_summary(conn: Connection, start: float, end: float) -> ExperimentSummary:
    """The same totals for every job submitted in a period, for the dashboard."""
    jobs = _jobs(
        conn, "created_at >= :start AND created_at < :end", {"start": to_db(start), "end": to_db(end)}
    )
    return summarise("period", jobs, attempts.list_for_jobs(conn, [job.job_id for job in jobs]), 0.0)


def _jobs(conn: Connection, where: str, params: dict) -> list[JobRow]:
    rows = conn.execute(text(f"SELECT * FROM jobs WHERE {where}"), params).mappings()
    return [JobRow.model_validate(row) for row in rows]


def _samples(conn: Connection, start: float, end: float) -> Iterable[UsageSample]:
    for chunk in usage.iter_range(conn, start, end):
        yield from chunk


def availability_report(conn: Connection, start: float, end: float) -> list[NodeAvailability]:
    window = max(end - start, 1.0)
    samples = list(_samples(conn, start, end))
    counts: dict[str, int] = {}
    for sample in samples:
        counts[sample.node_id] = counts.get(sample.node_id, 0) + 1
    sessions: dict[str, list[float]] = {}
    for session in sessionize(samples):
        length = min(session.end, end) - max(session.start, start)
        sessions.setdefault(session.node_id, []).append(max(0.0, length))
    return [
        NodeAvailability(
            node_id=node_id,
            logged_percent=min(100.0, 100 * count * SAMPLE_INTERVAL_SEC / window),
            available_percent=100 * sum(sessions.get(node_id, [])) / window,
            available_sec=sum(sessions.get(node_id, [])),
            sessions=len(sessions.get(node_id, [])),
        )
        for node_id, count in sorted(counts.items())
    ]


def data_quality_report(conn: Connection, start: float, end: float) -> DataQuality:
    """How many samples arrived per laptop, against one every 15 seconds."""
    rows = conn.execute(
        text(
            "SELECT node_id, COUNT(*) AS n FROM usage_samples WHERE ts_utc >= :start AND ts_utc < :end"
            " GROUP BY node_id ORDER BY node_id"
        ),
        {"start": to_db(start), "end": to_db(end)},
    )
    return DataQuality(int((end - start) / SAMPLE_INTERVAL_SEC), {node_id: n for node_id, n in rows})
