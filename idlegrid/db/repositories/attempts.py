"""Attempts: one row each time a job is given to a laptop."""

from __future__ import annotations

import json

from sqlalchemy import Connection, bindparam, text

from idlegrid.common.models import AttemptReport, AttemptStatus
from idlegrid.common.timeutil import to_db
from idlegrid.db.repositories.rows import AttemptRow

ACTIVE = "('ASSIGNED', 'RUNNING', 'PAUSED')"
# Length of the pause going on now, 0 if there is none. MySQL applies SET from left to right, so this must
# come before paused_since is changed.
CURRENT_PAUSE_SEC = "IF(paused_since IS NULL, 0, TIMESTAMPDIFF(MICROSECOND, paused_since, :now) / 1000000)"


def _rows(conn: Connection, sql: str, params: dict) -> list[AttemptRow]:
    return [AttemptRow.model_validate(row) for row in conn.execute(text(sql), params).mappings()]


def get(conn: Connection, attempt_id: str, *, lock: bool = False) -> AttemptRow | None:
    sql = "SELECT * FROM job_attempts WHERE attempt_id = :attempt_id" + (" FOR UPDATE" if lock else "")
    found = _rows(conn, sql, {"attempt_id": attempt_id})
    return found[0] if found else None


def list_for_job(conn: Connection, job_id: str) -> list[AttemptRow]:
    return list_for_jobs(conn, [job_id])


def list_for_jobs(conn: Connection, job_ids: list[str]) -> list[AttemptRow]:
    if not job_ids:
        return []
    sql = text("SELECT * FROM job_attempts WHERE job_id IN :ids ORDER BY job_id, attempt_no").bindparams(
        bindparam("ids", expanding=True)
    )
    return [AttemptRow.model_validate(row) for row in conn.execute(sql, {"ids": job_ids}).mappings()]


def update_from_report(conn: Connection, rep: AttemptReport, now: float) -> None:
    """Stores a laptop's RUNNING/PAUSED report. STARTING and UPLOADING change only the counters.

    The report doesn't say how long earlier pauses took, so each one is added here when it ends.
    """
    status = rep.status if rep.status in ("RUNNING", "PAUSED") else None
    paused_since = (rep.paused_since or now) if status == "PAUSED" else None
    conn.execute(
        text(
            f"UPDATE job_attempts SET total_pause_sec = total_pause_sec + IF(:paused_since IS NULL, {CURRENT_PAUSE_SEC}, 0),"
            " status = COALESCE(:status, status), paused_since = :paused_since,"
            " started_at = IF(:status IS NULL, started_at, COALESCE(started_at, :now)),"
            " active_seconds = :active_seconds, pause_count = :pause_count WHERE attempt_id = :attempt_id"
        ),
        {
            "status": status,
            "paused_since": to_db(paused_since),
            "now": to_db(now),
            "active_seconds": rep.active_seconds,
            "pause_count": rep.pause_count,
            "attempt_id": rep.attempt_id,
        },
    )


def finish(
    conn: Connection,
    attempt_id: str,
    status: AttemptStatus,
    now: float,
    *,
    end_reason: str,
    exit_code: int | None = None,
    active_seconds: float | None = None,
    metrics: dict | None = None,
    result_path: str | None = None,
    result_sha256: str | None = None,
) -> None:
    """Ends an attempt. Without a final `active_seconds`, the last reported value stays."""
    metrics = metrics or {}
    conn.execute(
        text(
            f"UPDATE job_attempts SET total_pause_sec = COALESCE(:total_pause_sec, total_pause_sec + {CURRENT_PAUSE_SEC}),"
            " status = :status, ended_at = :now, end_reason = :end_reason,"
            " paused_since = NULL, exit_code = :exit_code,"
            " active_seconds = COALESCE(:active_seconds, active_seconds),"
            " pause_count = COALESCE(:pause_count, pause_count),"
            " peak_cpu_percent = :peak_cpu, peak_ram_mb = :peak_ram, metrics = :metrics,"
            " result_path = :result_path, result_sha256 = :result_sha256 WHERE attempt_id = :attempt_id"
        ),
        {
            "status": status.value,
            "now": to_db(now),
            "end_reason": end_reason[:32],
            "exit_code": exit_code,
            "active_seconds": active_seconds,
            "pause_count": metrics.get("pause_count"),
            "total_pause_sec": metrics.get("total_pause_duration_sec"),
            "peak_cpu": metrics.get("peak_cpu_percent"),
            "peak_ram": metrics.get("peak_ram_mb"),
            "metrics": json.dumps(metrics) if metrics else None,
            "result_path": result_path,
            "result_sha256": result_sha256,
            "attempt_id": attempt_id,
        },
    )


def set_log_bytes(conn: Connection, attempt_id: str, log_bytes: int) -> None:
    conn.execute(
        text("UPDATE job_attempts SET log_bytes = :log_bytes WHERE attempt_id = :attempt_id"),
        {"log_bytes": log_bytes, "attempt_id": attempt_id},
    )


def paused_longer_than(
    conn: Connection, now: float, seconds: float, offline_after_sec: float
) -> list[AttemptRow]:
    """Paused too long on a laptop that is still online. Offline ones are lost, not migrated."""
    return _rows(
        conn,
        "SELECT a.* FROM job_attempts a JOIN nodes n ON n.node_id = a.node_id"
        " WHERE a.status = 'PAUSED' AND a.paused_since < :cutoff AND n.last_heartbeat_at >= :online",
        {"cutoff": to_db(now - seconds), "online": to_db(now - offline_after_sec)},
    )


def active_on_offline_nodes(conn: Connection, now: float, silent_sec: float) -> list[AttemptRow]:
    """Attempts on laptops that have sent no heartbeat for `silent_sec`."""
    return _rows(
        conn,
        "SELECT a.* FROM job_attempts a JOIN nodes n ON n.node_id = a.node_id"
        f" WHERE a.status IN {ACTIVE} AND n.last_heartbeat_at < :cutoff",
        {"cutoff": to_db(now - silent_sec)},
    )


def assigned_not_started(conn: Connection, now: float, start_timeout_sec: float) -> list[AttemptRow]:
    return _rows(
        conn,
        "SELECT * FROM job_attempts WHERE status = 'ASSIGNED' AND assigned_at < :cutoff",
        {"cutoff": to_db(now - start_timeout_sec)},
    )


def over_time_limit(conn: Connection, slack_sec: float) -> list[AttemptRow]:
    """Backstop for an agent that didn't stop its job at the time limit itself."""
    return _rows(
        conn,
        "SELECT a.* FROM job_attempts a JOIN jobs j ON j.job_id = a.job_id"
        " WHERE a.status = 'RUNNING' AND a.active_seconds > j.timeout_seconds + :slack",
        {"slack": slack_sec},
    )
