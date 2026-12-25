"""The simulator and the live analytics must mean the same thing by every metric (PRD 10.2.7)."""

from __future__ import annotations

from collections import Counter

import pytest

from idlegrid.common.models import JobStatus
from idlegrid.db import analytics
from idlegrid.db.repositories.rows import AttemptRow, JobRow
from idlegrid.dispatcher.policies import make_policy
from idlegrid.oracle.availability import EndReason, Session
from idlegrid.sim.engine import Simulator
from idlegrid.sim.metrics import summarise
from idlegrid.sim.traces import NodeTrace, NoPredictions
from idlegrid.sim.workload import SimJob, Workload


def test_same_run_gives_the_same_numbers():
    def laptop(node_id, *sessions):
        return NodeTrace(node_id, tuple(Session(node_id, *s) for s in sessions))

    # One pause, one migration, one lost laptop, and jobs that have to wait.
    laptops = [
        laptop("a", (0.0, 300.0, EndReason.ACTIVE), (450.0, 5000.0, EndReason.ACTIVE)),
        laptop("b", (0.0, 200.0, EndReason.GAP), (3000.0, 9000.0, EndReason.ACTIVE)),
        laptop("c", (100.0, 700.0, EndReason.BUSY)),
    ]
    jobs = tuple(SimJob(f"j{i}", 50.0 * i, 800.0, 800.0) for i in range(5))
    result = Simulator(
        laptops, Workload("test", jobs), make_policy("fifo_any"), NoPredictions(), 0.0, 20_000.0
    ).run()
    simulated = summarise(result)
    assert simulated.migrations and simulated.node_losses and simulated.preemptions

    job_rows = [
        JobRow.model_construct(
            job_id=j.job.job_id,
            created_at=j.created_at,
            completed_at=j.finished_at,
            status=JobStatus.COMPLETED,
        )
        for j in result.jobs
    ]
    numbers = Counter()
    attempt_rows = []
    for a in result.attempts:
        numbers[a.job_id] += 1
        attempt_rows.append(
            AttemptRow.model_construct(
                job_id=a.job_id,
                attempt_no=numbers[a.job_id],
                status=a.status,
                assigned_at=a.assigned_at,
                active_seconds=a.active_seconds,
                pause_count=a.pause_count,
            )
        )
    live = analytics.summarise("run", job_rows, attempt_rows, result.available_sec).model_dump()
    expected = simulated.as_dict()
    assert expected.pop("completed_share") == 1
    assert {name: live[name] for name in expected} == pytest.approx(expected)
