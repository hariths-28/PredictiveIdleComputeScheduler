"""Experiment runs: jobs submitted while a run is active are tagged with it."""

from __future__ import annotations

import json
import secrets

from sqlalchemy import Connection, text

from idlegrid.common.timeutil import to_db
from idlegrid.db.repositories.rows import ExperimentRow


def create(conn: Connection, name: str, policy: str, notes: str, config: dict, now: float) -> str:
    """Starts a run and makes it the only active one."""
    run_id = f"run_{secrets.token_hex(4)}"
    conn.execute(
        text("UPDATE experiment_runs SET is_active = FALSE, finished_at = :now WHERE is_active"),
        {"now": to_db(now)},
    )
    conn.execute(
        text(
            "INSERT INTO experiment_runs (run_id, name, policy, notes, config, is_active, started_at)"
            " VALUES (:run_id, :name, :policy, :notes, :config, TRUE, :now)"
        ),
        {
            "run_id": run_id,
            "name": name[:128],
            "policy": policy,
            "notes": notes,
            "config": json.dumps(config),
            "now": to_db(now),
        },
    )
    return run_id


def finish(conn: Connection, run_id: str, summary: dict, now: float) -> None:
    conn.execute(
        text(
            "UPDATE experiment_runs SET is_active = FALSE, finished_at = COALESCE(finished_at, :now),"
            " summary = :summary WHERE run_id = :run_id"
        ),
        {"now": to_db(now), "summary": json.dumps(summary), "run_id": run_id},
    )


def get(conn: Connection, run_id: str) -> ExperimentRow | None:
    row = conn.execute(
        text("SELECT * FROM experiment_runs WHERE run_id = :run_id"), {"run_id": run_id}
    ).mappings()
    found = row.first()
    return ExperimentRow.model_validate(found) if found else None


def get_active(conn: Connection) -> ExperimentRow | None:
    row = conn.execute(text("SELECT * FROM experiment_runs WHERE is_active LIMIT 1")).mappings().first()
    return ExperimentRow.model_validate(row) if row else None


def list_all(conn: Connection) -> list[ExperimentRow]:
    rows = conn.execute(text("SELECT * FROM experiment_runs ORDER BY started_at DESC")).mappings()
    return [ExperimentRow.model_validate(row) for row in rows]
