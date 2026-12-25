"""The scheduler: a background thread that keeps the grid moving (PRD 10.3.8).

Every 2 seconds, or sooner when something happens, `tick()` runs a list of small steps: notice laptops
that went away, move jobs that have been paused too long, and give queued jobs to idle laptops.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError

from idlegrid.common.models import AttemptStatus, StartJobPayload
from idlegrid.db.engine import DatabaseUnavailable
from idlegrid.db.repositories import attempts, jobs, nodes
from idlegrid.db.repositories.rows import JobRow, NodeRow
from idlegrid.db.repositories.scheduling import assign_job_to_node
from idlegrid.dispatcher.config import DispatcherConfig
from idlegrid.dispatcher.policies import Assignment, Policy, SchedJob, SchedNode, make_policy
from idlegrid.dispatcher.services.attempt_service import fail_attempt, requeue_attempt
from idlegrid.dispatcher.services.oracle_client import OracleClient

logger = logging.getLogger("idlegrid.dispatcher.scheduler")

SLOW_TICK_SEC = 1.0
TIME_LIMIT_SLACK_SEC = 60.0


def to_sched_job(job: JobRow) -> SchedJob:
    return SchedJob(
        job_id=job.job_id,
        priority=job.priority,
        queued_at=job.queued_at,
        est_runtime_sec=job.estimated_runtime_sec,
        ram_required_mb=job.ram_required_mb,
        kind=job.kind.value,
    )


def to_sched_node(node: NodeRow, now: float) -> SchedNode:
    return SchedNode(
        node_id=node.node_id,
        perf_score=node.perf_score or 1.0,
        elapsed_idle_sec=max(0.0, now - (node.available_since or now)),
        ram_available_mb=node.ram_available_mb or 0.0,
        input_precision=node.input_precision.value if node.input_precision else "NONE",
    )


class Scheduler:
    def __init__(
        self,
        engine: Engine,
        cfg: DispatcherConfig,
        oracle: OracleClient,
        hpo_tick: Callable[[float], int] = lambda now: 0,
    ):
        self.engine = engine
        self.cfg = cfg
        self.oracle = oracle
        self.hpo_tick = hpo_tick
        self.policy: Policy = make_policy(cfg.scheduler.policy, **cfg.policy_options(cfg.scheduler.policy))
        self.last_tick_at: float | None = None
        self._healthy_since: float | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    # ── Thread ──
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=5)

    def wake(self) -> None:
        """Run the next tick now: a job arrived, a laptop became idle or a result came in."""
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            self.tick(time.time())
            self._wake.wait(self.cfg.scheduler.tick_sec)
            self._wake.clear()

    def set_policy(self, name: str) -> None:
        self.policy = make_policy(name, **self.cfg.policy_options(name))
        self.cfg.scheduler.policy = name

    # ── One round ──
    def tick(self, now: float) -> None:
        started = time.monotonic()
        steps = (
            self._mark_offline,
            self._requeue_lost,
            self._requeue_unstarted,
            self._migrate_paused,
            self._stop_overtime,
            self._refresh_predictions,
            self.hpo_tick,
            self._assign_jobs,
        )
        # After a break (dispatcher restart, database outage, coordinator asleep) every laptop looks
        # silent. The clock for "lost" starts again, so running jobs survive the break.
        if self.last_tick_at is None or now - self.last_tick_at > self.cfg.scheduler.offline_after_sec:
            self._healthy_since = now
        for step in steps:
            try:
                step(now)
            except (DatabaseUnavailable, OperationalError) as e:
                logger.error("Database problem in %s: %s", getattr(step, "__name__", step), e)
                return  # last_tick_at stays old, which marks the break
            except Exception:
                logger.exception("Scheduler step %s failed", getattr(step, "__name__", step))
        self.last_tick_at = now
        took = time.monotonic() - started
        if took > SLOW_TICK_SEC:
            logger.warning("Slow scheduler tick: %.2f s", took)

    def _mark_offline(self, now: float) -> None:
        with self.engine.begin() as conn:
            for node_id in nodes.mark_stale_offline(conn, now, self.cfg.scheduler.offline_after_sec):
                logger.warning("node_id=%s is offline", node_id)

    def _requeue_each(self, found: list, status: AttemptStatus, reason: str, boost: int, now: float) -> None:
        for attempt in found:
            with self.engine.begin() as conn:
                requeue_attempt(conn, attempt.attempt_id, status, reason, now, boost)

    def _requeue_lost(self, now: float) -> None:
        cfg = self.cfg.scheduler
        silent_sec = cfg.offline_after_sec + cfg.lost_grace_sec
        if now - self._healthy_since < silent_sec:
            return
        with self.engine.connect() as conn:
            found = attempts.active_on_offline_nodes(conn, now, silent_sec)
        self._requeue_each(found, AttemptStatus.LOST, "node_offline", cfg.requeue_boost_lost, now)

    def _requeue_unstarted(self, now: float) -> None:
        cfg = self.cfg.scheduler
        with self.engine.connect() as conn:
            found = attempts.assigned_not_started(conn, now, cfg.start_timeout_sec)
        self._requeue_each(found, AttemptStatus.LOST, "start_timeout", cfg.requeue_boost_lost, now)

    def _migrate_paused(self, now: float) -> None:
        cfg = self.cfg.scheduler
        with self.engine.connect() as conn:
            found = attempts.paused_longer_than(conn, now, cfg.migrate_after_sec, cfg.offline_after_sec)
        self._requeue_each(found, AttemptStatus.MIGRATED, "owner_active", cfg.requeue_boost_migrated, now)

    def _stop_overtime(self, now: float) -> None:
        with self.engine.connect() as conn:
            found = attempts.over_time_limit(conn, TIME_LIMIT_SLACK_SEC)
        for attempt in found:
            with self.engine.begin() as conn:
                fail_attempt(conn, attempt.attempt_id, AttemptStatus.TIMED_OUT, "time_limit", now)

    def _refresh_predictions(self, now: float) -> None:
        if self.oracle.oracle is None:
            return
        with self.engine.connect() as conn:
            idle = nodes.list_schedulable(conn, now, self.cfg.scheduler.offline_after_sec)
        node_ids = [node.node_id for node in idle]
        if not self.oracle.due(node_ids, now):
            return
        predictions = self.oracle.refresh(node_ids, now)
        with self.engine.begin() as conn:
            for node_id, prediction in sorted(predictions.items()):
                nodes.set_prediction(conn, node_id, prediction)

    def _assign_jobs(self, now: float) -> None:
        with self.engine.connect() as conn:
            queue = {job.job_id: job for job in jobs.queued(conn)}
            free = nodes.list_schedulable(conn, now, self.cfg.scheduler.offline_after_sec)
        if not queue or not free:
            return
        predictions = {node.node_id: self.oracle.cached(node.node_id) for node in free}
        plan = self.policy.assign(
            [to_sched_job(j) for j in queue.values()], [to_sched_node(n, now) for n in free], predictions, now
        )
        for assignment in plan:
            self._start(assignment, queue[assignment.job_id], predictions, now)

    def _start(self, assignment: Assignment, job: JobRow, predictions: dict, now: float) -> None:
        attempt_id = f"{job.job_id}-a{job.attempts_count + 1}"
        payload = StartJobPayload(
            job_id=job.job_id,
            attempt_id=attempt_id,
            kind=job.kind,
            bundle_path=f"/api/v1/attempts/{attempt_id}/bundle",
            bundle_sha256=job.bundle_sha256,
            bundle_size=job.bundle_size,
            manifest=job.manifest,
            active_timeout_sec=job.timeout_seconds,
            migrate_after_sec=self.cfg.scheduler.migrate_after_sec,
        )
        with self.engine.begin() as conn:
            assigned = assign_job_to_node(
                conn,
                job_id=job.job_id,
                node_id=assignment.node_id,
                attempt_id=attempt_id,
                now=now,
                prediction=predictions.get(assignment.node_id),
                policy_name=self.policy.name,
                start_payload=payload.model_dump(mode="json"),
                required_sec=assignment.required_sec,
            )
        if assigned:
            logger.info(
                "attempt_id=%s assigned to node_id=%s by %s", attempt_id, assignment.node_id, self.policy.name
            )
