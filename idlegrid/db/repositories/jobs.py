"""Submitted jobs. A job may need several attempts, which live in job_attempts."""

from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy import Connection, bindparam, text

from idlegrid.common.models import JobManifest, JobStatus
from idlegrid.common.timeutil import to_db
from idlegrid.db.repositories.rows import JobRow


@dataclass(frozen=True)
class JobCreate:
    job_id: str
    user_id: str
    manifest: JobManifest
    bundle_path: str
    bundle_sha256: str
    bundle_size: int
    created_at: float
    priority: int = 0
    study_id: str | None = None
    trial_number: int | None = None
    experiment_run_id: str | None = None


def create(conn: Connection, job: JobCreate) -> JobRow:
    m = job.manifest
    values = {
        "job_id": job.job_id,
        "user_id": job.user_id,
        "job_name": m.job_name[:128],
        "kind": m.kind.value,
        "status": JobStatus.QUEUED.value,
        "priority": job.priority,
        "entrypoint": m.entrypoint,
        "args": json.dumps(m.args),
        "manifest": m.model_dump_json(),
        "bundle_path": job.bundle_path,
        "bundle_sha256": job.bundle_sha256,
        "bundle_size": job.bundle_size,
        "estimated_runtime_sec": m.estimated_runtime_sec,
        "timeout_seconds": m.timeout_seconds,
        "ram_required_mb": m.ram_required_mb,
        "study_id": job.study_id,
        "trial_number": job.trial_number,
        "experiment_run_id": job.experiment_run_id,
        "created_at": to_db(job.created_at),
        "queued_at": to_db(job.created_at),
    }
    conn.execute(
        text(f"INSERT INTO jobs ({', '.join(values)}) VALUES ({', '.join(':' + c for c in values)})"), values
    )
    return get(conn, job.job_id)


def get(conn: Connection, job_id: str) -> JobRow | None:
    row = conn.execute(text("SELECT * FROM jobs WHERE job_id = :job_id"), {"job_id": job_id}).mappings()
    found = row.first()
    return JobRow.model_validate(found) if found else None


def lock(conn: Connection, job_ids: set[str]) -> dict[str, JobRow]:
    """Locks these jobs until the transaction ends. Always call this before locking a node."""
    if not job_ids:
        return {}
    rows = conn.execute(
        text("SELECT * FROM jobs WHERE job_id IN :ids ORDER BY job_id FOR UPDATE").bindparams(
            bindparam("ids", expanding=True)
        ),
        {"ids": sorted(job_ids)},
    ).mappings()
    return {row["job_id"]: JobRow.model_validate(row) for row in rows}


def list_jobs(
    conn: Connection,
    *,
    status: list[JobStatus] | None = None,
    user_id: str | None = None,
    study_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[JobRow]:
    """Newest first."""
    where, params, binds = [], {"limit": limit, "offset": offset}, []
    if status:
        where.append("status IN :statuses")
        params["statuses"] = [s.value for s in status]
        binds.append(bindparam("statuses", expanding=True))
    if user_id:
        where.append("user_id = :user_id")
        params["user_id"] = user_id
    if study_id:
        where.append("study_id = :study_id")
        params["study_id"] = study_id
    condition = f"WHERE {' AND '.join(where)}" if where else ""
    sql = f"SELECT * FROM jobs {condition} ORDER BY created_at DESC, job_id LIMIT :limit OFFSET :offset"
    rows = conn.execute(text(sql).bindparams(*binds), params).mappings()
    return [JobRow.model_validate(row) for row in rows]


def queued(conn: Connection, limit: int = 200) -> list[JobRow]:
    rows = conn.execute(
        text("SELECT * FROM jobs WHERE status = 'QUEUED' ORDER BY priority DESC, queued_at LIMIT :limit"),
        {"limit": limit},
    ).mappings()
    return [JobRow.model_validate(row) for row in rows]


def set_status(conn: Connection, job_id: str, status: JobStatus, now: float) -> None:
    """For a job that is RUNNING or PAUSED. started_at keeps the first start."""
    conn.execute(
        text(
            "UPDATE jobs SET status = :status, started_at = COALESCE(started_at, :now) WHERE job_id = :job_id"
        ),
        {"status": status.value, "now": to_db(now), "job_id": job_id},
    )


def requeue(conn: Connection, job_id: str, now: float, priority_boost: int) -> None:
    conn.execute(
        text(
            "UPDATE jobs SET status = 'QUEUED', current_attempt_id = NULL, queued_at = :now,"
            " priority = priority + :boost WHERE job_id = :job_id"
        ),
        {"now": to_db(now), "boost": priority_boost, "job_id": job_id},
    )


def finish(
    conn: Connection,
    job_id: str,
    status: JobStatus,
    now: float,
    attempt_id: str | None = None,
    exit_code: int | None = None,
    error: str | None = None,
    objective_value: float | None = None,
) -> None:
    conn.execute(
        text(
            "UPDATE jobs SET status = :status, completed_at = :now, current_attempt_id = NULL,"
            " final_attempt_id = :attempt_id, exit_code = :exit_code, error_message = :error,"
            " objective_value = :objective_value WHERE job_id = :job_id"
        ),
        {
            "status": status.value,
            "now": to_db(now),
            "attempt_id": attempt_id,
            "exit_code": exit_code,
            "error": error,
            "objective_value": objective_value,
            "job_id": job_id,
        },
    )
