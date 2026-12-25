"""Team members and their API tokens. Only the SHA-256 of a token is ever stored."""

from __future__ import annotations

import hashlib
import secrets
import time

from sqlalchemy import Connection, text

from idlegrid.common.timeutil import to_db
from idlegrid.db.repositories.rows import UserRow

COLUMNS = "user_id, display_name, is_admin, created_at"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_user(conn: Connection, display_name: str, is_admin: bool = False) -> tuple[str, str]:
    """Returns (user_id, token). The token can't be recovered later, only replaced."""
    user_id, token = f"u_{secrets.token_hex(4)}", secrets.token_urlsafe(24)
    conn.execute(
        text(
            "INSERT INTO users (user_id, display_name, token_sha256, is_admin, created_at)"
            " VALUES (:user_id, :name, :token_hash, :is_admin, :now)"
        ),
        {
            "user_id": user_id,
            "name": display_name,
            "token_hash": _hash(token),
            "is_admin": is_admin,
            "now": to_db(time.time()),
        },
    )
    return user_id, token


def get_user_by_token(conn: Connection, token: str) -> UserRow | None:
    row = conn.execute(
        text(f"SELECT {COLUMNS} FROM users WHERE token_sha256 = :token_hash"), {"token_hash": _hash(token)}
    ).mappings()
    found = row.first()
    return UserRow.model_validate(found) if found else None


def rotate_token(conn: Connection, user_id: str) -> str:
    """Replaces the user's token; the old one stops working."""
    token = secrets.token_urlsafe(24)
    updated = conn.execute(
        text("UPDATE users SET token_sha256 = :token_hash WHERE user_id = :user_id"),
        {"token_hash": _hash(token), "user_id": user_id},
    )
    if updated.rowcount != 1:
        raise LookupError(f"no user {user_id!r}")
    return token


def list_users(conn: Connection) -> list[UserRow]:
    rows = conn.execute(text(f"SELECT {COLUMNS} FROM users ORDER BY display_name")).mappings()
    return [UserRow.model_validate(row) for row in rows]


def names(conn: Connection) -> dict[str, str]:
    """user_id -> display name, for the API views."""
    return {user.user_id: user.display_name for user in list_users(conn)}
