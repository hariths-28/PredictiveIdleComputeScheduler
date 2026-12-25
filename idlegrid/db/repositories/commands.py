"""Commands wait here until the laptop's next heartbeat collects them.

Delivery is at least once: a command is sent again until the laptop confirms it, and the laptop
ignores a command_id it has already handled.
"""

from __future__ import annotations

import json
import secrets

from sqlalchemy import Connection, text

from idlegrid.common.models import CommandResult, CommandType, NodeCommand
from idlegrid.common.timeutil import to_db
from idlegrid.db.repositories.rows import CommandRow


def enqueue(
    conn: Connection, node_id: str, type: CommandType, payload: dict, attempt_id: str | None, now: float
) -> str:
    command_id = f"cmd_{secrets.token_hex(6)}"
    conn.execute(
        text(
            "INSERT INTO node_commands (command_id, node_id, attempt_id, type, payload, created_at)"
            " VALUES (:command_id, :node_id, :attempt_id, :type, :payload, :now)"
        ),
        {
            "command_id": command_id,
            "node_id": node_id,
            "attempt_id": attempt_id,
            "type": type.value,
            "payload": json.dumps(payload),
            "now": to_db(now),
        },
    )
    return command_id


def pending_for_node(
    conn: Connection, node_id: str, now: float, redeliver_after_sec: float = 15
) -> list[NodeCommand]:
    """Commands to put in this heartbeat's response, oldest first, marked as delivered."""
    rows = conn.execute(
        text(
            "SELECT * FROM node_commands WHERE node_id = :node_id AND acked_at IS NULL"
            " AND (delivered_at IS NULL OR delivered_at < :cutoff) ORDER BY created_at, command_id"
        ),
        {"node_id": node_id, "cutoff": to_db(now - redeliver_after_sec)},
    ).mappings()
    commands = [CommandRow.model_validate(row) for row in rows]
    for command in commands:
        conn.execute(
            text(
                "UPDATE node_commands SET delivered_at = :now, delivery_count = delivery_count + 1"
                " WHERE command_id = :command_id"
            ),
            {"now": to_db(now), "command_id": command.command_id},
        )
    return [
        NodeCommand(
            command_id=c.command_id,
            type=c.type,
            attempt_id=c.attempt_id,
            payload=c.payload,
            created_at=c.created_at,
        )
        for c in commands
    ]


def get_for_node(conn: Connection, node_id: str, command_id: str) -> CommandRow | None:
    row = conn.execute(
        text("SELECT * FROM node_commands WHERE command_id = :command_id AND node_id = :node_id"),
        {"command_id": command_id, "node_id": node_id},
    ).mappings()
    found = row.first()
    return CommandRow.model_validate(found) if found else None


def apply_results(conn: Connection, node_id: str, results: list[CommandResult], now: float) -> None:
    for result in results:
        conn.execute(
            text(
                "UPDATE node_commands SET acked_at = :now, ok = :ok, error = :error"
                " WHERE command_id = :command_id AND node_id = :node_id AND acked_at IS NULL"
            ),
            {
                "now": to_db(now),
                "ok": result.ok,
                "error": result.error[:255] if result.error else None,
                "command_id": result.command_id,
                "node_id": node_id,
            },
        )


def abort_pending(conn: Connection, attempt_id: str) -> bool:
    return bool(
        conn.execute(
            text(
                "SELECT COUNT(*) FROM node_commands"
                " WHERE attempt_id = :attempt_id AND type = 'ABORT' AND acked_at IS NULL"
            ),
            {"attempt_id": attempt_id},
        ).scalar_one()
    )


def withdraw(conn: Connection, attempt_id: str, now: float) -> None:
    """The attempt is over, so commands for it that were never confirmed must not be sent again."""
    conn.execute(
        text(
            "UPDATE node_commands SET acked_at = :now, ok = FALSE, error = 'withdrawn'"
            " WHERE attempt_id = :attempt_id AND acked_at IS NULL"
        ),
        {"now": to_db(now), "attempt_id": attempt_id},
    )
