"""The snapshot the live dashboard shows."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from sqlalchemy import Connection, Engine

from idlegrid.common.models import JobStatus, StudyView, TelemetrySnapshot
from idlegrid.db.repositories import experiments, jobs, nodes
from idlegrid.dispatcher.config import DispatcherConfig
from idlegrid.dispatcher.services.node_service import NodeService
from idlegrid.dispatcher.services.views import job_views, node_views

SNAPSHOT_MAX_AGE_SEC = 0.9
RECENT_JOBS = 50
ACTIVE = [JobStatus.QUEUED, JobStatus.ASSIGNED, JobStatus.RUNNING, JobStatus.PAUSED]


class Telemetry:
    """Builds one snapshot per second at most and shares it, however many dashboards are open."""

    def __init__(
        self,
        engine: Engine,
        cfg: DispatcherConfig,
        node_service: NodeService,
        study_views: Callable[[Connection], list[StudyView]] = lambda conn: [],
    ):
        self.engine = engine
        self.cfg = cfg
        self.node_service = node_service
        self.study_views = study_views
        self._lock = threading.Lock()
        self._built_at = 0.0
        self._json = ""

    def snapshot_json(self) -> str:
        with self._lock:
            if time.monotonic() - self._built_at > SNAPSHOT_MAX_AGE_SEC:
                self._json = self._build().model_dump_json()
                self._built_at = time.monotonic()
            return self._json

    def _build(self) -> TelemetrySnapshot:
        with self.engine.connect() as conn:
            shown = {job.job_id: job for job in jobs.list_jobs(conn, limit=RECENT_JOBS)}
            shown |= {job.job_id: job for job in jobs.list_jobs(conn, status=ACTIVE, limit=200)}
            newest_first = sorted(shown.values(), key=lambda job: job.created_at, reverse=True)
            experiment = experiments.get_active(conn)
            return TelemetrySnapshot(
                server_time=time.time(),
                nodes=node_views(conn, nodes.list_all(conn), self.node_service.latest_metrics),
                jobs=job_views(conn, newest_first),
                studies=self.study_views(conn),
                active_policy=self.cfg.scheduler.policy,
                active_experiment_run_id=experiment.run_id if experiment else None,
            )
