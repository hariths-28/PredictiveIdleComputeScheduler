"""Optuna studies as IdleGrid sees them. Optuna keeps its own tables in a separate database."""

from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy import Connection, bindparam, text

from idlegrid.common.models import StudySpec, StudyStatus
from idlegrid.common.timeutil import to_db
from idlegrid.db.repositories.rows import StudyRow


@dataclass(frozen=True)
class TrialTotals:
    in_flight: int = 0
    reference_sec: float = 0.0  # compute time of completed trials, as if run on the reference laptop


def create(
    conn: Connection,
    *,
    study_id: str,
    optuna_study_name: str,
    user_id: str,
    spec: StudySpec,
    bundle_path: str,
    bundle_sha256: str,
    experiment_run_id: str | None,
    now: float,
) -> None:
    values = {
        "study_id": study_id,
        "optuna_study_name": optuna_study_name,
        "user_id": user_id,
        "name": spec.name[:128],
        "direction": spec.direction,
        "spec": spec.model_dump_json(),
        "status": StudyStatus.RUNNING.value,
        "n_trials": spec.n_trials,
        "max_parallel": spec.max_parallel,
        "objective_bundle_path": bundle_path,
        "objective_bundle_sha256": bundle_sha256,
        "priority": spec.priority,
        "experiment_run_id": experiment_run_id,
        "created_at": to_db(now),
    }
    conn.execute(
        text(f"INSERT INTO hpo_studies ({', '.join(values)}) VALUES ({', '.join(':' + c for c in values)})"),
        values,
    )


def get(conn: Connection, study_id: str, *, lock: bool = False) -> StudyRow | None:
    sql = "SELECT * FROM hpo_studies WHERE study_id = :study_id" + (" FOR UPDATE" if lock else "")
    row = conn.execute(text(sql), {"study_id": study_id}).mappings().first()
    return StudyRow.model_validate(row) if row else None


def list_all(conn: Connection, status: StudyStatus | None = None, limit: int = 50) -> list[StudyRow]:
    """Newest first."""
    where = "WHERE status = :status" if status else ""
    rows = conn.execute(
        text(f"SELECT * FROM hpo_studies {where} ORDER BY created_at DESC LIMIT :limit"),
        {"status": status.value if status else None, "limit": limit},
    ).mappings()
    return [StudyRow.model_validate(row) for row in rows]


def update_progress(conn: Connection, study_id: str, *, asked: int, completed: int, failed: int) -> None:
    conn.execute(
        text(
            "UPDATE hpo_studies SET asked = :asked, completed = :completed, failed = :failed"
            " WHERE study_id = :study_id"
        ),
        {"asked": asked, "completed": completed, "failed": failed, "study_id": study_id},
    )


def set_best(conn: Connection, study_id: str, value: float, params: dict, trial_number: int) -> None:
    conn.execute(
        text(
            "UPDATE hpo_studies SET best_value = :value, best_params = :params, best_trial_number = :number"
            " WHERE study_id = :study_id"
        ),
        {"value": value, "params": json.dumps(params), "number": trial_number, "study_id": study_id},
    )


def set_status(conn: Connection, study_id: str, status: StudyStatus, now: float) -> None:
    finished_at = None if status == StudyStatus.RUNNING else to_db(now)
    conn.execute(
        text(
            "UPDATE hpo_studies SET status = :status, finished_at = :finished_at WHERE study_id = :study_id"
        ),
        {"status": status.value, "finished_at": finished_at, "study_id": study_id},
    )


def trial_totals(conn: Connection, study_ids: list[str]) -> dict[str, TrialTotals]:
    if not study_ids:
        return {}
    rows = conn.execute(
        text(
            "SELECT j.study_id, SUM(j.status IN ('QUEUED', 'ASSIGNED', 'RUNNING', 'PAUSED')),"
            " SUM(IF(j.status = 'COMPLETED', a.active_seconds * COALESCE(n.perf_score, 1), 0))"
            " FROM jobs j LEFT JOIN job_attempts a ON a.attempt_id = j.final_attempt_id"
            " LEFT JOIN nodes n ON n.node_id = a.node_id WHERE j.study_id IN :ids GROUP BY j.study_id"
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": study_ids},
    )
    return {study_id: TrialTotals(int(active), float(seconds or 0)) for study_id, active, seconds in rows}
