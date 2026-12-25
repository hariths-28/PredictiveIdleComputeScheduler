"""The critical transaction: giving one job to one laptop, never twice."""

from __future__ import annotations

from sqlalchemy import Connection, text

from idlegrid.common.models import CommandType, IdlePrediction, JobStatus, NodeStatus
from idlegrid.common.timeutil import to_db
from idlegrid.db.repositories import commands, jobs, nodes


def assign_job_to_node(
    conn: Connection,
    *,
    job_id: str,
    node_id: str,
    attempt_id: str,
    now: float,
    prediction: IdlePrediction | None,
    policy_name: str,
    start_payload: dict,
    required_sec: float | None = None,
) -> bool:
    """Returns False, having changed nothing, if the job or the laptop is no longer free.

    Both rows are locked before they are checked, so two schedulers can't both see them as free.
    """
    job = jobs.lock(conn, {job_id}).get(job_id)
    if job is None or job.status != JobStatus.QUEUED:
        return False
    node = nodes.get(conn, node_id, lock=True)
    if (
        node is None
        or node.status.value not in nodes.IDLE_STATUSES
        or node.current_attempt_id is not None
        or not node.accepting_jobs
    ):
        return False

    conn.execute(
        text(
            "INSERT INTO job_attempts (attempt_id, job_id, attempt_no, node_id, status, policy_name,"
            " experiment_run_id, assigned_at, predicted_q20_sec, predicted_q50_sec, required_sec)"
            " VALUES (:attempt_id, :job_id, :attempt_no, :node_id, 'ASSIGNED', :policy_name,"
            " :experiment_run_id, :now, :q20, :q50, :required_sec)"
        ),
        {
            "attempt_id": attempt_id,
            "job_id": job_id,
            "attempt_no": job.attempts_count + 1,
            "node_id": node_id,
            "policy_name": policy_name,
            "experiment_run_id": job.experiment_run_id,
            "now": to_db(now),
            "q20": prediction.q20_sec if prediction else None,
            "q50": prediction.q50_sec if prediction else None,
            "required_sec": required_sec,
        },
    )
    conn.execute(
        text(
            "UPDATE jobs SET status = 'ASSIGNED', current_attempt_id = :attempt_id,"
            " attempts_count = attempts_count + 1 WHERE job_id = :job_id"
        ),
        {"attempt_id": attempt_id, "job_id": job_id},
    )
    conn.execute(
        text("UPDATE nodes SET current_attempt_id = :attempt_id WHERE node_id = :node_id"),
        {"attempt_id": attempt_id, "node_id": node_id},
    )
    nodes.set_status(conn, node_id, NodeStatus.RUNNING_JOB, now)
    commands.enqueue(conn, node_id, CommandType.START, start_payload, attempt_id, now)
    return True
