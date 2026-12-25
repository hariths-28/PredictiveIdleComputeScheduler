"""Registry of trained idle-time models. At most one is active."""

from __future__ import annotations

import json

from sqlalchemy import Connection, text

from idlegrid.common.timeutil import to_db
from idlegrid.db.repositories.rows import ModelRow


def register(
    conn: Connection,
    model_id: str,
    path: str,
    variant: str,
    trained_at: float,
    train_from: float,
    train_to: float,
    metrics: dict,
    notes: str = "",
) -> None:
    conn.execute(
        text(
            "INSERT INTO oracle_models (model_id, path, variant, trained_at, train_from, train_to, metrics,"
            " notes) VALUES (:model_id, :path, :variant, :trained_at, :train_from, :train_to, :metrics, :notes)"
        ),
        {
            "model_id": model_id,
            "path": path,
            "variant": variant,
            "trained_at": to_db(trained_at),
            "train_from": to_db(train_from),
            "train_to": to_db(train_to),
            "metrics": json.dumps(metrics),
            "notes": notes,
        },
    )


def get_active(conn: Connection) -> ModelRow | None:
    row = conn.execute(text("SELECT * FROM oracle_models WHERE is_active LIMIT 1")).mappings().first()
    return ModelRow.model_validate(row) if row else None


def set_active(conn: Connection, model_id: str) -> None:
    known = conn.execute(
        text("SELECT COUNT(*) FROM oracle_models WHERE model_id = :model_id"), {"model_id": model_id}
    ).scalar_one()
    if not known:
        raise LookupError(f"no model {model_id!r}")
    conn.execute(text("UPDATE oracle_models SET is_active = (model_id = :model_id)"), {"model_id": model_id})
