"""Everything that happens when a laptop sends a heartbeat (PRD 10.3.6)."""

from __future__ import annotations

import logging
from collections.abc import Callable

from sqlalchemy import Connection, Engine

from idlegrid.common.models import (
    SCHEMA_VERSION,
    TERMINAL_ATTEMPT_STATUSES,
    AgentRuntimeOverrides,
    AttemptStatus,
    CommandType,
    Heartbeat,
    HeartbeatResponse,
    IdlePrediction,
    JobStatus,
    NodeMetrics,
    NodeStatus,
)
from idlegrid.db.repositories import attempts, commands, jobs, nodes
from idlegrid.db.repositories.rows import NodeRow, UserRow
from idlegrid.dispatcher.config import DispatcherConfig
from idlegrid.dispatcher.errors import ApiError, forbidden
from idlegrid.dispatcher.services.attempt_service import fail_attempt, requeue_attempt
from idlegrid.dispatcher.status import compute_node_status

logger = logging.getLogger("idlegrid.dispatcher.nodes")

IDLE = {NodeStatus.IDLE_SAFE, NodeStatus.IDLE_RISKY}
# Reasons for refusing a START that say nothing bad about the job, so it goes back in the queue.
RETRY_ELSEWHERE = {"host_active", "busy", "not_accepting", "bundle_integrity", "download_failed"}


class NodeService:
    def __init__(
        self,
        engine: Engine,
        cfg: DispatcherConfig,
        cached_prediction: Callable[[str], IdlePrediction | None] = lambda node_id: None,
        wake_scheduler: Callable[[], None] = lambda: None,
    ):
        self.engine = engine
        self.cfg = cfg
        self.cached_prediction = cached_prediction
        self.wake_scheduler = wake_scheduler
        self.latest_metrics: dict[str, NodeMetrics] = {}  # for the dashboard only

    def handle_heartbeat(self, hb: Heartbeat, user: UserRow, client_ip: str, now: float) -> HeartbeatResponse:
        if hb.schema_version.split(".")[0] != SCHEMA_VERSION.split(".")[0]:
            raise ApiError(
                426,
                "schema_mismatch",
                f"This agent speaks {hb.schema_version}, the dispatcher {SCHEMA_VERSION}",
            )
        cfg = self.cfg.scheduler
        with self.engine.begin() as conn:
            node = nodes.get(conn, hb.node_id)
            if node and node.owner_user_id != user.user_id and not user.is_admin:
                raise forbidden("This laptop is registered to another user")

            self._lock_jobs(conn, hb, node)
            self._apply_command_results(conn, hb, now)
            self._apply_attempt_report(conn, hb, node, now)

            node = nodes.get(conn, hb.node_id, lock=True)
            status = compute_node_status(
                hb,
                last_heartbeat_at=now,
                now=now,
                # The second half covers a laptop still stopping or uploading an attempt we already closed.
                has_attempt=bool(node and node.current_attempt_id) or hb.current_attempt is not None,
                accepting_jobs=node.accepting_jobs if node else True,
                prediction=self.cached_prediction(hb.node_id),
                offline_after_sec=cfg.offline_after_sec,
                safe_window_sec=cfg.safe_window_sec,
                expected_worker_env_hash=cfg.expected_worker_env_hash,
            )
            available_since = None
            if status in IDLE:
                available_since = (node.available_since if node else None) or now
            previous = nodes.upsert_from_heartbeat(
                conn, hb, user.user_id, client_ip, status, available_since, now
            )
            pending = commands.pending_for_node(conn, hb.node_id, now, cfg.command_redeliver_after_sec)

        self.latest_metrics[hb.node_id] = hb.metrics
        if previous != status:
            logger.info(
                "node_id=%s %s -> %s", hb.node_id, previous.value if previous else "new", status.value
            )
            if status in IDLE:
                self.wake_scheduler()
        return HeartbeatResponse(
            server_time=now,
            node_status=status,
            commands=pending,
            heartbeat_interval_sec=cfg.heartbeat_interval_sec,
            config_overrides=AgentRuntimeOverrides(
                migrate_after_sec=cfg.migrate_after_sec, resume_after_idle_sec=cfg.resume_after_idle_sec
            ),
        )

    def _lock_jobs(self, conn: Connection, hb: Heartbeat, node: NodeRow | None) -> None:
        """Locks every job this heartbeat may change, all at once and before any node (see repositories)."""
        attempt_ids = {node.current_attempt_id} if node and node.current_attempt_id else set()
        if hb.current_attempt:
            attempt_ids.add(hb.current_attempt.attempt_id)
        for result in hb.command_results:
            command = commands.get_for_node(conn, hb.node_id, result.command_id)
            if command and command.attempt_id:
                attempt_ids.add(command.attempt_id)
        found = [attempts.get(conn, attempt_id) for attempt_id in attempt_ids]
        jobs.lock(conn, {attempt.job_id for attempt in found if attempt})

    def _apply_command_results(self, conn: Connection, hb: Heartbeat, now: float) -> None:
        for result in hb.command_results:
            command = commands.get_for_node(conn, hb.node_id, result.command_id)
            refused_start = (
                command and command.type == CommandType.START and command.acked_at is None and not result.ok
            )
            if refused_start:
                reason = result.error or "start_failed"
                if reason in RETRY_ELSEWHERE:
                    boost = self.cfg.scheduler.requeue_boost_lost
                    requeue_attempt(
                        conn, command.attempt_id, AttemptStatus.LOST, reason, now, boost, abort=False
                    )
                else:
                    fail_attempt(conn, command.attempt_id, AttemptStatus.FAILED, reason, now, abort=False)
        commands.apply_results(conn, hb.node_id, hb.command_results, now)

    def _apply_attempt_report(
        self, conn: Connection, hb: Heartbeat, node: NodeRow | None, now: float
    ) -> None:
        report = hb.current_attempt
        if report is None:
            self._check_forgotten_attempt(conn, node, now)
            return
        attempt = attempts.get(conn, report.attempt_id)
        if attempt is None or attempt.node_id != hb.node_id or attempt.status in TERMINAL_ATTEMPT_STATUSES:
            # Fencing: this laptop missed that its attempt is over (it was offline, for example).
            if node and not commands.abort_pending(conn, report.attempt_id):
                logger.warning("node_id=%s runs stale attempt_id=%s", hb.node_id, report.attempt_id)
                payload = {"reason": "fenced"}
                commands.enqueue(conn, hb.node_id, CommandType.ABORT, payload, report.attempt_id, now)
            return
        attempts.update_from_report(conn, report, now)
        if report.status in ("RUNNING", "PAUSED"):
            jobs.set_status(conn, attempt.job_id, JobStatus(report.status), now)

    def _check_forgotten_attempt(self, conn: Connection, node: NodeRow | None, now: float) -> None:
        """The laptop was running an attempt and no longer knows about it, so its agent restarted."""
        attempt = attempts.get(conn, node.current_attempt_id) if node and node.current_attempt_id else None
        if attempt and attempt.status in (AttemptStatus.RUNNING, AttemptStatus.PAUSED):
            boost = self.cfg.scheduler.requeue_boost_lost
            requeue_attempt(
                conn, attempt.attempt_id, AttemptStatus.LOST, "agent_restarted", now, boost, abort=False
            )
