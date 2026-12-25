"""Ending an attempt. Every way a job can leave a laptop goes through `close_attempt`."""

from __future__ import annotations

import logging

from sqlalchemy import Connection

from idlegrid.common.models import (
    TERMINAL_ATTEMPT_STATUSES,
    AttemptStatus,
    CommandType,
    JobStatus,
)
from idlegrid.db.repositories import attempts, commands, jobs, nodes
from idlegrid.db.repositories.rows import AttemptRow, JobRow

logger = logging.getLogger("idlegrid.dispatcher.attempts")


def close_attempt(
    conn: Connection,
    attempt_id: str,
    status: AttemptStatus,
    reason: str,
    now: float,
    *,
    abort: bool = True,
    **result,
) -> tuple[JobRow, AttemptRow] | None:
    """Ends an attempt and frees its laptop. Returns None if it was already over.

    The job is locked first, so of two events racing to end the same attempt (its result arriving
    just as it is being migrated, say) exactly one wins. With `abort`, the laptop is told to stop.
    The caller then decides what happens to the job: requeue or finish.
    """
    found = attempts.get(conn, attempt_id)
    if found is None:
        return None
    job = jobs.lock(conn, {found.job_id})[found.job_id]
    attempt = attempts.get(conn, attempt_id)
    if attempt.status in TERMINAL_ATTEMPT_STATUSES or job.current_attempt_id != attempt_id:
        return None
    attempts.finish(conn, attempt_id, status, now, end_reason=reason, **result)
    nodes.clear_attempt(conn, attempt.node_id, attempt_id)
    commands.withdraw(conn, attempt_id, now)
    if abort:
        commands.enqueue(conn, attempt.node_id, CommandType.ABORT, {"reason": reason}, attempt_id, now)
    logger.info(
        "attempt_id=%s job_id=%s node_id=%s ended: %s (%s)",
        attempt_id, job.job_id, attempt.node_id, status.value, reason,
    )  # fmt: skip
    return job, attempt


def requeue_attempt(
    conn: Connection,
    attempt_id: str,
    status: AttemptStatus,
    reason: str,
    now: float,
    priority_boost: int,
    *,
    abort: bool = True,
) -> bool:
    """The laptop can't go on, but the job can: put it back in the queue for another laptop."""
    closed = close_attempt(conn, attempt_id, status, reason, now, abort=abort)
    if closed is None:
        return False
    jobs.requeue(conn, closed[0].job_id, now, priority_boost)
    return True


def fail_attempt(
    conn: Connection, attempt_id: str, status: AttemptStatus, reason: str, now: float, *, abort: bool = True
) -> bool:
    """The job itself can't go on: FAILED, TIMED_OUT or CANCELLED for both the attempt and the job."""
    closed = close_attempt(conn, attempt_id, status, reason, now, abort=abort)
    if closed is None:
        return False
    jobs.finish(conn, closed[0].job_id, JobStatus(status.value), now, attempt_id, error=reason)
    return True
