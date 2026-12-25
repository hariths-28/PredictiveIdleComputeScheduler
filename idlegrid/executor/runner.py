"""
Top-level JobRunner executing packaged grid bundles, handling signals and packaging results.
"""

import sys
import time
import logging
import threading
import uuid
from pathlib import Path
from typing import Optional, Callable, Union

from idlegrid.common.models import JobManifest, JobResult, JobStatus
from idlegrid.packager.bundle import JobUnpackager, ResultPackager
from idlegrid.executor.process_controller import ProcessController

logger = logging.getLogger("GridExecutor.JobRunner")

RESULT_LOG_CHARS = 64 * 1024  # JobResult carries only the end of each stream


class JobRunner:
    """
    Executes a job bundle on the local worker node.
    Provides methods to run, pause, resume, cancel, and retrieve results.
    """

    def __init__(
        self,
        base_workspace_dir: Union[str, Path] = "./workspaces/jobs",
        log_callback: Optional[Callable[[str, str], None]] = None,
        status_callback: Optional[Callable[[JobStatus], None]] = None,
        low_priority: bool = True,
        max_job_cores: Optional[int] = None,
    ):
        self.base_workspace_dir = Path(base_workspace_dir).resolve()
        self.base_workspace_dir.mkdir(parents=True, exist_ok=True)
        self.log_callback = log_callback
        self.status_callback = status_callback
        self.low_priority = low_priority
        self.max_job_cores = max_job_cores

        self.attempt_id: Optional[str] = None
        self.manifest: Optional[JobManifest] = None
        self.workspace_dir: Optional[Path] = None
        self.controller: Optional[ProcessController] = None
        self.job_result: Optional[JobResult] = None
        self._thread: Optional[threading.Thread] = None

    def setup_workspace(
        self,
        bundle_source: Union[bytes, str, Path],
        workspace_name: Optional[str] = None,
        job_id_override: Optional[str] = None,
    ) -> JobManifest:
        """
        Unpacks the job bundle into its own new directory. On a worker, workspace_name is the
        attempt ID, so two attempts at the same job never share files.
        """
        manifest = JobUnpackager.read_manifest(bundle_source)
        manifest.job_id = job_id_override or manifest.job_id or f"job_{uuid.uuid4().hex[:10]}"
        workspace = self.base_workspace_dir / (workspace_name or manifest.job_id)
        workspace.mkdir()  # raises FileExistsError rather than touching an earlier run
        JobUnpackager.extract_bundle(bundle_source, workspace)

        self.attempt_id = workspace_name
        self.manifest = manifest
        self.workspace_dir = workspace
        return manifest

    def run_sync(
        self,
        bundle_source: Optional[Union[bytes, str, Path]] = None,
        manifest: Optional[JobManifest] = None,
        workspace_dir: Optional[Union[str, Path]] = None,
        active_timeout_sec: Optional[float] = None,
    ) -> JobResult:
        """
        Executes the job synchronously and returns the JobResult.
        The time limit (default: the manifest's) counts only unpaused seconds.
        """
        if bundle_source is not None:
            self.setup_workspace(bundle_source)
        elif manifest is not None and workspace_dir is not None:
            self.manifest = manifest
            self.workspace_dir = Path(workspace_dir).resolve()

        if not self.manifest or not self.workspace_dir:
            raise ValueError("No valid job manifest or workspace available to run.")

        entrypoint_path = self.workspace_dir / self.manifest.entrypoint
        if not entrypoint_path.exists():
            result = JobResult(
                job_id=self.manifest.job_id,
                attempt_id=self.attempt_id,
                status=JobStatus.FAILED,
                exit_code=-1,
                error_message=f"Entrypoint script '{self.manifest.entrypoint}' not found in workspace.",
            )
            self.job_result = result
            return result

        command = [sys.executable, str(entrypoint_path)] + self.manifest.args

        self.controller = ProcessController(
            command=command,
            cwd=self.workspace_dir,
            env=self.manifest.env_vars,
            log_callback=self.log_callback,
            status_callback=self.status_callback,
            low_priority=self.low_priority,
            max_job_cores=self.max_job_cores,
        )

        started = self.controller.start()
        if not started:
            result = JobResult(
                job_id=self.manifest.job_id,
                attempt_id=self.attempt_id,
                status=JobStatus.FAILED,
                exit_code=-1,
                error_message="Process controller failed to spawn process.",
            )
            self.job_result = result
            return result

        exit_code = self.controller.wait(timeout=active_timeout_sec or self.manifest.timeout_seconds)

        self.job_result = JobResult(
            job_id=self.manifest.job_id,
            attempt_id=self.attempt_id,
            status=self.controller.status,
            exit_code=exit_code,
            stdout=self.controller.stdout[-RESULT_LOG_CHARS:],
            stderr=self.controller.stderr[-RESULT_LOG_CHARS:],
            metrics=self.controller.metrics,
            completed_at=time.time(),
        )

        # Package results inside the workspace
        result_bundle_path = self.workspace_dir / "result_bundle.zip"
        ResultPackager.create_result_bundle(
            workspace_dir=self.workspace_dir,
            job_result=self.job_result,
            output_bundle_path=result_bundle_path,
        )

        return self.job_result

    def run_async(
        self,
        bundle_source: Optional[Union[bytes, str, Path]] = None,
        on_complete: Optional[Callable[[JobResult], None]] = None,
        active_timeout_sec: Optional[float] = None,
    ):
        """Runs the job asynchronously in a background worker thread. on_complete is always called."""

        def _target():
            try:
                res = self.run_sync(bundle_source=bundle_source, active_timeout_sec=active_timeout_sec)
            except Exception as e:
                logger.exception("The job could not be run")
                res = self.job_result = JobResult(
                    job_id=(self.manifest and self.manifest.job_id) or "unknown",
                    attempt_id=self.attempt_id,
                    status=JobStatus.FAILED,
                    error_message=f"{type(e).__name__}: {e}",
                )
            if on_complete:
                try:
                    on_complete(res)
                except Exception as e:
                    logger.error(f"Error in on_complete callback: {e}")

        self._thread = threading.Thread(target=_target, daemon=True)
        self._thread.start()

    def wait(self, timeout: Optional[float] = None) -> Optional[JobResult]:
        """Waits for the background execution thread to finish."""
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        return self.job_result

    def pause(self) -> bool:
        """Signal preemption: suspend the running job."""
        if self.controller:
            return self.controller.pause()
        return False

    def resume(self) -> bool:
        """Signal node idle: resume the suspended job."""
        if self.controller:
            return self.controller.resume()
        return False

    def cancel(self):
        """Cancel/terminate the running job."""
        if self.controller:
            self.controller.terminate(force=True)

    @property
    def current_status(self) -> JobStatus:
        if self.controller:
            return self.controller.status
        return JobStatus.QUEUED

    @property
    def pid(self) -> Optional[int]:
        return self.controller.pid if self.controller else None

    @property
    def is_paused(self) -> bool:
        return bool(self.controller and self.controller.is_paused)

    def job_pids(self) -> set[int]:
        return self.controller.job_pids() if self.controller else set()

    def active_seconds(self) -> float:
        return self.controller.active_seconds() if self.controller else 0.0
