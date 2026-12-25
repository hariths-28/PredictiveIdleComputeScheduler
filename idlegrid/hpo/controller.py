"""Runs tuning studies on the grid (PRD 10.5.6). Lives inside the Dispatcher.

Each scheduler tick calls `tick()`, which compares two lists for every running study: the trials
Optuna has handed out, and the jobs that run them. Finished jobs are reported to Optuna, and new
trials are started while there is room. Nothing is remembered between ticks, so a restart of the
Dispatcher in the middle of a study needs no special handling.

A job that moves to another laptop is still the same trial; Optuna never hears about it.
"""

from __future__ import annotations

import io
import json
import logging
import secrets
import statistics
import time
import zipfile
from collections.abc import Callable
from typing import TYPE_CHECKING, BinaryIO

from sqlalchemy import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from idlegrid.common.models import (
    TERMINAL_JOB_STATUSES,
    JobStatus,
    StudySpec,
    StudyStatus,
    StudyView,
    TrialView,
)
from idlegrid.db.repositories import attempts, experiments, jobs, nodes, studies
from idlegrid.db.repositories.rows import JobRow, StudyRow, UserRow
from idlegrid.dispatcher.errors import ApiError, forbidden, not_found
from idlegrid.dispatcher.services.blob_store import BlobStore
from idlegrid.dispatcher.services.job_service import JobService
from idlegrid.hpo.bundle import build_trial_bundle
from idlegrid.hpo.spec import to_distributions

if TYPE_CHECKING:
    import optuna

logger = logging.getLogger("idlegrid.hpo")

MAX_TRIALS = 1000


def max_failures(n_trials: int) -> float:
    """A study with more failed trials than this is stopped: the objective itself is probably broken."""
    return max(3, 0.2 * n_trials)


class HpoController:
    def __init__(
        self,
        engine: Engine,
        job_service: JobService,
        blobs: BlobStore,
        storage_factory: Callable[[], optuna.storages.BaseStorage],
    ):
        self.engine = engine
        self.job_service = job_service
        self.blobs = blobs
        self.storage_factory = storage_factory
        self._studies: dict[str, optuna.Study] = {}

    # ── API ──
    def create_study(self, spec: StudySpec, bundle: BinaryIO, user: UserRow) -> StudyView:
        try:
            to_distributions(spec)
        except ValueError as e:
            raise ApiError(400, "invalid_search_space", str(e)) from e
        study_id = f"study_{secrets.token_hex(4)}"
        path = f"bundles/{study_id}.zip"
        limit = self.job_service.cfg.server.max_bundle_mb * 1024**2
        sha256, _ = self.blobs.save(path, bundle, limit)
        try:
            self._check_objective(path, spec)
            self._create_optuna_study(study_id, spec)
            with self.engine.begin() as conn:
                run = experiments.get_active(conn)
                studies.create(
                    conn,
                    study_id=study_id,
                    optuna_study_name=f"idlegrid-{study_id}",
                    user_id=user.user_id,
                    spec=spec,
                    bundle_path=path,
                    bundle_sha256=sha256,
                    experiment_run_id=run.run_id if run else None,
                    now=time.time(),
                )
        except Exception:
            self.blobs.path(path).unlink(missing_ok=True)
            raise
        logger.info("study_id=%s created: %s, %d trials", study_id, spec.name, spec.n_trials)
        self.job_service.wake_scheduler()
        return self.get_study(study_id)

    def _check_objective(self, path: str, spec: StudySpec) -> None:
        self.job_service.check_bundle(self.blobs.path(path))
        with zipfile.ZipFile(self.blobs.path(path)) as bundle:
            if f"{spec.objective_module}.py" not in bundle.namelist():
                raise ApiError(400, "bundle_invalid", f"The bundle has no {spec.objective_module}.py")

    def _create_optuna_study(self, study_id: str, spec: StudySpec) -> None:
        import optuna

        try:
            optuna.create_study(
                study_name=f"idlegrid-{study_id}", storage=self.storage_factory(), direction=spec.direction
            )
        except SQLAlchemyError as e:
            logger.error("Optuna's database can't be used: %s", e)
            message = "Optuna's database can't be used. See docs/runbook/database.md"
            raise ApiError(503, "optuna_unavailable", message) from e

    def cancel_study(self, study_id: str, user: UserRow) -> StudyView:
        with self.engine.begin() as conn:
            study = studies.get(conn, study_id, lock=True)
            if study is None:
                raise not_found("Study")
            if study.user_id != user.user_id and not user.is_admin:
                raise forbidden("Only the study's owner or an admin can cancel it")
            if study.status == StudyStatus.RUNNING:
                self._stop(conn, study, StudyStatus.CANCELLED, time.time())
        return self.get_study(study_id)

    def _stop(self, conn: Connection, study: StudyRow, status: StudyStatus, now: float) -> None:
        """Ends a study early and cancels its remaining jobs."""
        rows = jobs.list_jobs(conn, study_id=study.study_id, limit=MAX_TRIALS)
        for job in jobs.lock(conn, {job.job_id for job in rows}).values():
            self.job_service.cancel_locked(conn, job)
        studies.set_status(conn, study.study_id, status, now)
        logger.info("study_id=%s stopped: %s", study.study_id, status.value)

    # ── Scheduler ──
    def tick(self, now: float) -> int:
        """Moves every running study forward. Returns how many trial jobs were created."""
        with self.engine.connect() as conn:
            running = studies.list_all(conn, StudyStatus.RUNNING)
        created = 0
        for study in running:
            try:
                created += self._advance(study.study_id, now)
            except Exception:
                logger.exception("study_id=%s could not be advanced", study.study_id)
        return created

    def _advance(self, study_id: str, now: float) -> int:
        from optuna.trial import TrialState

        with self.engine.begin() as conn:
            study = studies.get(conn, study_id, lock=True)
            if study.status != StudyStatus.RUNNING:
                return 0
            optuna_study = self._optuna_study(study)
            by_trial = {
                job.trial_number: job for job in jobs.list_jobs(conn, study_id=study_id, limit=MAX_TRIALS)
            }
            created = 0
            for trial in optuna_study.get_trials(deepcopy=False, states=(TrialState.RUNNING,)):
                job = by_trial.get(trial.number)
                if job is None:  # the Dispatcher stopped between asking Optuna and creating the job
                    by_trial[trial.number] = self._create_trial_job(conn, study, trial.number, trial.params)
                    created += 1
                elif job.status == JobStatus.COMPLETED:
                    optuna_study.tell(trial.number, job.objective_value)
                elif job.status in TERMINAL_JOB_STATUSES:
                    optuna_study.tell(trial.number, state=TrialState.FAIL)

            failed = len(optuna_study.get_trials(deepcopy=False, states=(TrialState.FAIL,)))
            if failed > max_failures(study.n_trials):
                self._store_progress(conn, study, optuna_study)
                self._stop(conn, study, StudyStatus.FAILED, now)
                return created

            asked = len(optuna_study.get_trials(deepcopy=False))
            in_flight = sum(job.status not in TERMINAL_JOB_STATUSES for job in by_trial.values())
            distributions = to_distributions(study.spec)
            while asked < study.n_trials and in_flight < study.max_parallel:
                trial = optuna_study.ask(fixed_distributions=distributions)
                self._create_trial_job(conn, study, trial.number, trial.params)
                asked, in_flight, created = asked + 1, in_flight + 1, created + 1

            self._store_progress(conn, study, optuna_study)
            if asked >= study.n_trials and in_flight == 0:
                studies.set_status(conn, study_id, StudyStatus.COMPLETED, now)
                logger.info("study_id=%s completed", study_id)
            return created

    def _optuna_study(self, study: StudyRow) -> optuna.Study:
        """Kept between ticks, because the sampler's random state lives in this object."""
        if study.study_id not in self._studies:
            import optuna

            # Offset the seed after a restart, or the sampler would repeat its first suggestions.
            seed = None if study.spec.seed is None else study.spec.seed + study.asked
            sampler = optuna.samplers.TPESampler(seed=seed, constant_liar=True, multivariate=True)
            self._studies[study.study_id] = optuna.load_study(
                study_name=study.optuna_study_name, storage=self.storage_factory(), sampler=sampler
            )
        return self._studies[study.study_id]

    def _create_trial_job(self, conn: Connection, study: StudyRow, number: int, params: dict) -> JobRow:
        objective = self.blobs.path(study.objective_bundle_path).read_bytes()
        estimate = self._runtime_estimate(conn, study)
        bundle = build_trial_bundle(objective, params, study.study_id, number, study.spec, estimate)
        return self.job_service.create_job(
            conn,
            io.BytesIO(bundle),
            study.user_id,
            priority=study.priority,
            study_id=study.study_id,
            trial_number=number,
            experiment_run_id=study.experiment_run_id,
        )

    def _runtime_estimate(self, conn: Connection, study: StudyRow) -> float | None:
        """Median time of this study's finished trials, converted to the reference laptop."""
        done = jobs.list_jobs(conn, status=[JobStatus.COMPLETED], study_id=study.study_id, limit=MAX_TRIALS)
        speeds = {node.node_id: node.perf_score or 1.0 for node in nodes.list_all(conn)}
        finals = {job.final_attempt_id for job in done}
        times = [
            attempt.active_seconds * speeds[attempt.node_id]
            for attempt in attempts.list_for_jobs(conn, [job.job_id for job in done])
            if attempt.attempt_id in finals
        ]
        return statistics.median(times) if times else None

    def _store_progress(self, conn: Connection, study: StudyRow, optuna_study: optuna.Study) -> None:
        from optuna.trial import TrialState

        trials = optuna_study.get_trials(deepcopy=False)
        completed = [t for t in trials if t.state == TrialState.COMPLETE]
        failed = sum(t.state == TrialState.FAIL for t in trials)
        studies.update_progress(
            conn, study.study_id, asked=len(trials), completed=len(completed), failed=failed
        )
        if completed:
            choose = max if study.direction == "maximize" else min
            best = choose(completed, key=lambda t: t.value)
            studies.set_best(conn, study.study_id, best.value, best.params, best.number)

    # ── Views ──
    def study_views(self, conn: Connection) -> list[StudyView]:
        rows = studies.list_all(conn)
        totals = studies.trial_totals(conn, [row.study_id for row in rows])
        return [self._view(row, totals.get(row.study_id, studies.TrialTotals())) for row in rows]

    @staticmethod
    def _view(study: StudyRow, totals: studies.TrialTotals) -> StudyView:
        wall_time = (study.finished_at or time.time()) - study.created_at
        return StudyView(
            **study.model_dump(include=StudyView.model_fields.keys()),
            in_flight=totals.in_flight,
            wall_time_sec=wall_time,
            sequential_estimate_sec=totals.reference_sec,
            speedup_estimate=totals.reference_sec / wall_time if totals.reference_sec and wall_time else None,
        )

    def get_study(self, study_id: str) -> StudyView:
        with self.engine.connect() as conn:
            study = studies.get(conn, study_id)
            if study is None:
                raise not_found("Study")
            totals = studies.trial_totals(conn, [study_id])
            view = self._view(study, totals.get(study_id, studies.TrialTotals()))
            rows = jobs.list_jobs(conn, study_id=study_id, limit=MAX_TRIALS)
            tries = {a.attempt_id: a for a in attempts.list_for_jobs(conn, [job.job_id for job in rows])}
        view.trials = []
        for job in sorted(rows, key=lambda job: job.trial_number):
            attempt = tries.get(job.current_attempt_id or job.final_attempt_id or "")
            view.trials.append(
                TrialView(
                    trial_number=job.trial_number,
                    job_id=job.job_id,
                    status=job.status,
                    node_id=attempt.node_id if attempt else None,
                    value=job.objective_value,
                    params=self._trial_params(job),
                    active_seconds=attempt.active_seconds if attempt else 0.0,
                    attempts=job.attempts_count,
                )
            )
        return view

    def _trial_params(self, job: JobRow) -> dict:
        with zipfile.ZipFile(self.blobs.path(job.bundle_path)) as bundle:
            return json.loads(bundle.read("params.json"))
