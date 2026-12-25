"""Laptops: one row each, updated by every heartbeat, plus a history of status changes."""

from __future__ import annotations

from sqlalchemy import Connection, text

from idlegrid.common.models import Heartbeat, IdlePrediction, NodeStatus
from idlegrid.common.timeutil import to_db
from idlegrid.db.repositories.rows import NodeRow

IDLE_STATUSES = (NodeStatus.IDLE_SAFE.value, NodeStatus.IDLE_RISKY.value)


def get(conn: Connection, node_id: str, *, lock: bool = False) -> NodeRow | None:
    """With lock=True the row stays ours until the transaction ends."""
    sql = "SELECT * FROM nodes WHERE node_id = :node_id" + (" FOR UPDATE" if lock else "")
    row = conn.execute(text(sql), {"node_id": node_id}).mappings().first()
    return NodeRow.model_validate(row) if row else None


def list_all(conn: Connection) -> list[NodeRow]:
    rows = conn.execute(text("SELECT * FROM nodes ORDER BY hostname, node_id")).mappings()
    return [NodeRow.model_validate(row) for row in rows]


def upsert_from_heartbeat(
    conn: Connection,
    hb: Heartbeat,
    owner_user_id: str,
    last_ip: str,
    status: NodeStatus,
    available_since: float | None,
    now: float,
) -> NodeStatus | None:
    """Stores what the laptop just reported and returns its previous status (None = first heartbeat).

    `owner_user_id` and `accepting_jobs` are only written the first time: a node keeps its owner, and
    `accepting_jobs` belongs to the drain/undrain buttons.
    """
    previous = conn.execute(
        text("SELECT status FROM nodes WHERE node_id = :node_id FOR UPDATE"), {"node_id": hb.node_id}
    ).scalar()
    values = {
        "hostname": hb.hostname[:255],
        "os": hb.capabilities.os,
        "os_release": hb.capabilities.os_release[:64],
        "arch": hb.capabilities.arch[:16],
        "python_version": hb.capabilities.python_version[:16],
        "agent_version": hb.capabilities.agent_version[:16],
        "cpu_count": hb.capabilities.cpu_count,
        "ram_total_mb": round(hb.capabilities.ram_total_mb),
        "perf_score": hb.capabilities.perf_score,
        "input_method": hb.capabilities.input_method[:32],
        "input_precision": hb.capabilities.input_precision.value,
        "can_prevent_sleep": hb.capabilities.can_prevent_sleep,
        "worker_env_hash": hb.capabilities.worker_env_hash[:64],
        "require_ac_power": hb.sharing.require_ac_power,
        "dedicated_mode": hb.sharing.dedicated_mode,
        "status": status.value,
        "host_state": hb.host_state.value,
        "cpu_percent": hb.metrics.cpu_percent,
        "host_cpu_percent": hb.metrics.host_cpu_percent,
        "ram_percent": hb.metrics.ram_percent,
        "ram_available_mb": round(hb.metrics.ram_available_mb),
        "user_inactivity_sec": hb.metrics.user_inactivity_sec,
        "on_ac_power": hb.power.on_ac_power,
        "battery_percent": hb.power.battery_percent,
        "available_since": to_db(available_since),
        "last_ip": last_ip[:45],
        "last_heartbeat_at": to_db(now),
    }
    if previous is None:
        columns = ["node_id", "owner_user_id", "first_seen_at", *values]
        sql = f"INSERT INTO nodes ({', '.join(columns)}) VALUES ({', '.join(':' + c for c in columns)})"
        values |= {"owner_user_id": owner_user_id, "first_seen_at": to_db(now)}
    else:
        sql = f"UPDATE nodes SET {', '.join(f'{c} = :{c}' for c in values)} WHERE node_id = :node_id"
    conn.execute(text(sql), values | {"node_id": hb.node_id})
    if previous != status.value:
        _record_status_change(conn, hb.node_id, previous, status, now)
    return NodeStatus(previous) if previous else None


def _record_status_change(
    conn: Connection, node_id: str, previous: str | None, status: NodeStatus, now: float
) -> None:
    conn.execute(
        text(
            "INSERT INTO node_status_events (node_id, from_status, to_status, at)"
            " VALUES (:node_id, :previous, :status, :now)"
        ),
        {"node_id": node_id, "previous": previous, "status": status.value, "now": to_db(now)},
    )


def set_status(conn: Connection, node_id: str, status: NodeStatus, now: float) -> bool:
    """Returns True if the status changed (and was added to the history)."""
    node = get(conn, node_id, lock=True)
    if node is None or node.status == status:
        return False
    conn.execute(
        text("UPDATE nodes SET status = :status WHERE node_id = :node_id"),
        {"status": status.value, "node_id": node_id},
    )
    _record_status_change(conn, node_id, node.status.value, status, now)
    return True


def mark_stale_offline(conn: Connection, now: float, offline_after_sec: float) -> list[str]:
    """Marks laptops whose last heartbeat is too old as OFFLINE and returns their IDs."""
    stale = conn.execute(
        text(
            "SELECT node_id FROM nodes WHERE last_heartbeat_at < :cutoff AND status <> 'OFFLINE'"
            " ORDER BY node_id FOR UPDATE"
        ),
        {"cutoff": to_db(now - offline_after_sec)},
    ).scalars()
    changed = [node_id for node_id in stale.all() if set_status(conn, node_id, NodeStatus.OFFLINE, now)]
    for node_id in changed:
        set_available_since(conn, node_id, None)
    return changed


def list_schedulable(conn: Connection, now: float, offline_after_sec: float) -> list[NodeRow]:
    """Idle laptops with a fresh heartbeat, no job, and an owner who accepts jobs."""
    rows = conn.execute(
        text(
            "SELECT * FROM nodes WHERE status IN ('IDLE_SAFE', 'IDLE_RISKY') AND current_attempt_id IS NULL"
            " AND accepting_jobs AND last_heartbeat_at >= :cutoff ORDER BY node_id"
        ),
        {"cutoff": to_db(now - offline_after_sec)},
    ).mappings()
    return [NodeRow.model_validate(row) for row in rows]


def set_prediction(conn: Connection, node_id: str, pred: IdlePrediction) -> None:
    conn.execute(
        text(
            "UPDATE nodes SET predicted_q10_sec = :q10, predicted_q20_sec = :q20, predicted_q50_sec = :q50,"
            " prediction_method = :method, prediction_model = :model, prediction_at = :made_at"
            " WHERE node_id = :node_id"
        ),
        {
            "q10": pred.q10_sec,
            "q20": pred.q20_sec,
            "q50": pred.q50_sec,
            "method": pred.method,
            "model": pred.model_version,
            "made_at": to_db(pred.made_at),
            "node_id": node_id,
        },
    )


def set_accepting(conn: Connection, node_id: str, accepting: bool) -> None:
    conn.execute(
        text("UPDATE nodes SET accepting_jobs = :accepting WHERE node_id = :node_id"),
        {"accepting": accepting, "node_id": node_id},
    )


def set_available_since(conn: Connection, node_id: str, ts: float | None) -> None:
    conn.execute(
        text("UPDATE nodes SET available_since = :ts WHERE node_id = :node_id"),
        {"ts": to_db(ts), "node_id": node_id},
    )


def clear_attempt(conn: Connection, node_id: str, attempt_id: str) -> None:
    """Frees the laptop, but only if it still holds this attempt."""
    conn.execute(
        text(
            "UPDATE nodes SET current_attempt_id = NULL"
            " WHERE node_id = :node_id AND current_attempt_id = :attempt_id"
        ),
        {"node_id": node_id, "attempt_id": attempt_id},
    )
