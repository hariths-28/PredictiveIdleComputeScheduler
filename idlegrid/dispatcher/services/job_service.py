"""Jobs from submission to result (PRD 10.3.7)."""

from __future__ import annotations

import io
import json
import logging
import secrets
import tempfile
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import Connection, Engine

from idlegrid.common.models import (
    TERMINAL_ATTEMPT_STATUSES,
    TERMINAL_JOB_STATUSES,
    AttemptStatus,
    CommandType,
    JobKind,
    JobManifest,
    JobResult,
    JobStatus,
    LogChunk,
)
from idlegrid.common.paths import EXAMPLE_JOBS_DIR
from idlegrid.common.timeutil import iso_utc
from idlegrid.db.repositories import attempts, commands, experiments, jobs, nodes
from idlegrid.db.repositories.rows import AttemptRow, JobRow, UserRow
from idlegrid.dispatcher.config import DispatcherConfig
from idlegrid.dispatcher.errors import ApiError, forbidden, not_found, stale_attempt
from idlegrid.dispatcher.services.attempt_service import close_attempt, fail_attempt
from idlegrid.dispatcher.services.blob_store import BlobStore
from idlegrid.executor.platform import check_job_env
from idlegrid.packager.bundle import BundleRejected, JobPackager, JobUnpackager

logger = logging.getLogger("idlegrid.dispatcher.jobs")

# Dashboard demo buttons: script, its arguments, name, rough runtime in seconds.
PRESETS = {
    "pi": ("monte_carlo_pi.py", ["200000000"], "Monte Carlo Pi", 40),
    "matrix": ("matrix_stress.py", ["1200", "100"], "Matrix stress test", 30),
    "ml": ("tabular_ml_train.py", ["100000", "300"], "Random forest training", 30),
}
MAX_RUNTIME_ESTIMATE_SEC = 86_400
MAX_RAM_MB = 8192


class JobService:
    def __init__(
        self,
        engine: Engine,
        cfg: DispatcherConfig,
        blobs: BlobStore,
        wake_scheduler: Callable[[], None] = lambda: None,
    ):
        self.engine = engine
        self.cfg = cfg
        self.blobs = blobs
        self.wake_scheduler = wake_scheduler

    # ── Submitting ──
    def submit_bundle(self, bundle: BinaryIO, user: UserRow) -> JobRow:
        with self.engine.begin() as conn:
            job = self.create_job(conn, bundle, user.user_id)
        self.wake_scheduler()
        return job

    def submit_script(self, filename: str, script: bytes, user: UserRow) -> JobRow:
        """A plain .py file, as dropped on the dashboard."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / Path(filename).name
            path.write_bytes(script)
            return self.submit_bundle(io.BytesIO(JobPackager.create_bundle(path)), user)

    def submit_preset(self, preset: str, user: UserRow) -> JobRow:
        if preset not in PRESETS:
            raise ApiError(400, "unknown_preset", f"Choose one of {', '.join(PRESETS)}")
        script, args, name, runtime = PRESETS[preset]
        bundle = JobPackager.create_bundle(
            EXAMPLE_JOBS_DIR / script, job_name=name, args=args, estimated_runtime_sec=runtime
        )
        return self.submit_bundle(io.BytesIO(bundle), user)

    def create_job(
        self,
        conn: Connection,
        bundle: BinaryIO,
        user_id: str,
        *,
        priority: int = 0,
        study_id: str | None = None,
        trial_number: int | None = None,
        experiment_run_id: str | None = None,
    ) -> JobRow:
        """Checks the bundle, stores it and queues the job. The job ID is always ours, never the bundle's."""
        job_id = f"job_{secrets.token_hex(5)}"
        relative = f"bundles/{job_id}.zip"
        sha256, size = self.blobs.save(relative, bundle, self.cfg.server.max_bundle_mb * 1024**2)
        try:
            manifest = self.check_bundle(self.blobs.path(relative))
            manifest.job_id = job_id
            if experiment_run_id is None and (active := experiments.get_active(conn)):
                experiment_run_id = active.run_id
            job = jobs.create(
                conn,
                jobs.JobCreate(
                    job_id=job_id,
                    user_id=user_id,
                    manifest=manifest,
                    bundle_path=relative,
                    bundle_sha256=sha256,
                    bundle_size=size,
                    created_at=time.time(),
                    priority=priority,
                    study_id=study_id,
                    trial_number=trial_number,
                    experiment_run_id=experiment_run_id,
                ),
            )
        except Exception:
            self.blobs.path(relative).unlink(missing_ok=True)
            raise
        logger.info("job_id=%s queued: %s (%d bytes)", job_id, manifest.job_name, size)
        return job

    def check_bundle(self, path: Path) -> JobManifest:
        try:
            manifest = JobUnpackager.read_manifest(path)
            with zipfile.ZipFile(path) as bundle:
                JobUnpackager.check_members(bundle, path.parent)
            check_job_env(manifest.env_vars)
        except BundleRejected as e:
            raise ApiError(400, "bundle_invalid", str(e)) from e
        except ValueError as e:
            raise ApiError(400, "bundle_invalid", str(e)) from e
        limits = (
            ("estimated_runtime_sec", manifest.estimated_runtime_sec, MAX_RUNTIME_ESTIMATE_SEC),
            ("timeout_seconds", manifest.timeout_seconds, self.cfg.server.max_timeout_sec),
            ("ram_required_mb", manifest.ram_required_mb, MAX_RAM_MB),
        )
        for name, value, maximum in limits:
            if not 1 <= value <= maximum:
                raise ApiError(400, "bundle_invalid", f"{name} must be between 1 and {maximum}, not {value}")
        return manifest

    # ── Control ──
    def _owned_job(self, conn: Connection, job_id: str, user: UserRow) -> JobRow:
        job = jobs.lock(conn, {job_id}).get(job_id)
        if job is None:
            raise not_found("Job")
        if job.user_id != user.user_id and not user.is_admin:
            raise forbidden("Only the job's owner or an admin can do this")
        return job

    def cancel(self, job_id: str, user: UserRow) -> None:
        """Cancelling a finished job changes nothing."""
        with self.engine.begin() as conn:
            self.cancel_locked(conn, self._owned_job(conn, job_id, user))
        self.wake_scheduler()

    def cancel_locked(self, conn: Connection, job: JobRow) -> None:
        now = time.time()
        if job.status in TERMINAL_JOB_STATUSES:
            return
        if job.current_attempt_id:
            fail_attempt(conn, job.current_attempt_id, AttemptStatus.CANCELLED, "cancelled", now)
        else:
            jobs.finish(conn, job.job_id, JobStatus.CANCELLED, now, error="cancelled")

    def send_manual(self, job_id: str, user: UserRow, command: CommandType) -> None:
        """PAUSE or RESUME by hand, used in demos."""
        with self.engine.begin() as conn:
            job = self._owned_job(conn, job_id, user)
            if job.current_attempt_id is None:
                raise ApiError(409, "not_running", "The job is not on a laptop right now")
            attempt = attempts.get(conn, job.current_attempt_id)
            commands.enqueue(conn, attempt.node_id, command, {}, attempt.attempt_id, time.time())

    # ── What the laptop running an attempt calls ──
    def attempt_for_agent(self, conn: Connection, attempt_id: str, user: UserRow) -> AttemptRow:
        attempt = attempts.get(conn, attempt_id)
        if attempt is None:
            raise not_found("Attempt")
        node = nodes.get(conn, attempt.node_id)
        if node.owner_user_id != user.user_id and not user.is_admin:
            raise forbidden("This attempt runs on another user's laptop")
        return attempt

    def bundle_for_attempt(self, attempt_id: str, user: UserRow) -> Path:
        with self.engine.connect() as conn:
            attempt = self.attempt_for_agent(conn, attempt_id, user)
            if attempt.status in TERMINAL_ATTEMPT_STATUSES:
                raise stale_attempt()
            return self.blobs.path(jobs.get(conn, attempt.job_id).bundle_path)

    def append_log(self, attempt_id: str, offset: int, text: str, user: UserRow) -> int:
        """Adds log text sent by a laptop. Text we already have is skipped, so resending is harmless."""
        data = text.encode("utf-8")
        with self.engine.begin() as conn:
            self.attempt_for_agent(conn, attempt_id, user)
            attempt = attempts.get(conn, attempt_id, lock=True)
            if attempt.status in TERMINAL_ATTEMPT_STATUSES:
                raise stale_attempt()
            already_stored = attempt.log_bytes - offset
            if already_stored < 0 or already_stored >= len(data):
                return attempt.log_bytes  # a gap, or nothing new: the laptop continues from here
            if attempt.log_bytes == 0:
                self.blobs.append_log(attempt.job_id, self._log_header(conn, attempt))
            new = data[already_stored:]
            attempts.set_log_bytes(conn, attempt_id, attempt.log_bytes + len(new))
            self.blobs.append_log(attempt.job_id, new)
            return attempt.log_bytes + len(new)

    @staticmethod
    def _log_header(conn: Connection, attempt: AttemptRow) -> bytes:
        hostname = nodes.get(conn, attempt.node_id).hostname
        started = iso_utc(time.time())
        return (
            f"===== attempt {attempt.attempt_no} on {hostname} ({attempt.node_id}) at {started} =====\n"
        ).encode()

    def accept_result(
        self, attempt_id: str, result: JobResult, bundle: BinaryIO | None, user: UserRow
    ) -> None:
        """Stores a finished attempt's result, unless the job has moved on (409)."""
        now = time.time()
        with self.engine.connect() as conn:
            attempt = self.attempt_for_agent(conn, attempt_id, user)
            if attempt.status in TERMINAL_ATTEMPT_STATUSES:
                raise stale_attempt()
        path = sha256 = None
        if bundle is not None:
            path = f"results/{attempt_id}.zip"
            sha256, _ = self.blobs.save(path, bundle, self.cfg.server.max_result_mb * 1024**2)

        metrics = result.metrics.model_dump(exclude={"cpu_percent_samples", "ram_mb_samples"})
        metrics["artifact_files"] = result.artifact_files
        with self.engine.begin() as conn:
            job = jobs.lock(conn, {attempt.job_id})[attempt.job_id]
            status, error, value = result.status, result.error_message, None
            if job.kind == JobKind.HPO_TRIAL and status == JobStatus.COMPLETED:
                value = self._read_objective(path)
                if value is None:
                    status, error = JobStatus.FAILED, "The trial wrote no objective value"
            closed = close_attempt(
                conn,
                attempt_id,
                AttemptStatus(status.value),
                status.value.lower(),
                now,
                abort=False,
                exit_code=result.exit_code,
                active_seconds=result.metrics.active_seconds,
                metrics=metrics,
                result_path=path,
                result_sha256=sha256,
            )
            if closed is None:
                raise stale_attempt()
            jobs.finish(conn, job.job_id, status, now, attempt_id, result.exit_code, error, value)
        self.wake_scheduler()

    def _read_objective(self, result_path: str | None) -> float | None:
        if result_path is None:
            return None
        try:
            with zipfile.ZipFile(self.blobs.path(result_path)) as bundle:
                return float(json.loads(bundle.read("output/objective.json"))["value"])
        except (KeyError, ValueError, TypeError, zipfile.BadZipFile):
            return None

    # ── Reading ──
    def read_logs(self, job_id: str, offset: int) -> LogChunk:
        with self.engine.connect() as conn:
            job = jobs.get(conn, job_id)
        if job is None:
            raise not_found("Job")
        text, next_offset, at_end = self.blobs.read_log(job_id, offset)
        return LogChunk(
            job_id=job_id,
            offset=offset,
            next_offset=next_offset,
            text=text,
            complete=at_end and job.status in TERMINAL_JOB_STATUSES,
        )

    def result_path(self, job_id: str) -> Path:
        with self.engine.connect() as conn:
            job = jobs.get(conn, job_id)
            if job is None:
                raise not_found("Job")
            attempt = attempts.get(conn, job.final_attempt_id) if job.final_attempt_id else None
        if attempt is None or attempt.result_path is None:
            raise not_found("Result")
        return self.blobs.path(attempt.result_path)
