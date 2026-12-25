"""Runs the jobs the dispatcher sends to this laptop, one at a time (PRD 10.1.10).

An attempt goes through STARTING, RUNNING (or PAUSED) and UPLOADING. The worker's own thread calls
`step()` twice a second; it starts jobs, sends their logs and uploads results. The kill switch calls
`pause()` and `resume()` from its thread, and never waits for the network.
"""

from __future__ import annotations

import json
import logging
import queue
import shutil
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import psutil

from idlegrid.agent.client import (
    BundleIntegrityError,
    DispatcherClient,
    DispatcherUnavailable,
    RequestRejected,
    StaleAttemptError,
)
from idlegrid.agent.config import AgentConfig
from idlegrid.agent.power import PowerGuard
from idlegrid.common.models import (
    AttemptReport,
    CommandResult,
    CommandType,
    JobResult,
    JobStatus,
    NodeCommand,
    StartJobPayload,
)
from idlegrid.executor.runner import JobRunner

logger = logging.getLogger("idlegrid.agent.worker")

LOG_INTERVAL_SEC = 2.0
LOG_CHUNK_BYTES = 256 * 1024
REMEMBERED_COMMANDS = 500
FIRST_RETRY_SEC = 5.0
LAST_RETRY_SEC = 300.0
GIVE_UP_UPLOADING_SEC = 24 * 3600.0


class StartRefused(Exception):
    """The reason goes back to the dispatcher, which then picks another laptop or fails the job."""


@dataclass
class Attempt:
    attempt_id: str
    job_id: str
    runner: JobRunner | None = None  # None while starting, and for a result left by an earlier run
    result: JobResult | None = None  # set once the job has ended
    in_outbox: bool = False
    aborted: bool = False
    paused_at: float | None = None
    manual_pause: bool = False
    log_offset: int = 0
    next_log_at: float = 0.0
    next_upload_at: float = 0.0
    retry_sec: float = FIRST_RETRY_SEC
    ended_at: float = field(default_factory=time.time)


class Worker:
    def __init__(
        self,
        cfg: AgentConfig,
        client: DispatcherClient,
        host_state: Callable[[], str],
        clock_offset: Callable[[], float] = lambda: 0.0,
        on_change: Callable[[], None] = lambda: None,
        power: PowerGuard | None = None,
    ):
        self.cfg = cfg
        self.client = client
        self.host_state = host_state
        self.clock_offset = clock_offset
        self.on_change = on_change  # asks for an early heartbeat, so the dashboard reacts quickly
        self.power = power or PowerGuard()
        self.current: Attempt | None = None
        self._lock = threading.RLock()  # guards `current` and pausing/resuming its job
        self._commands: queue.Queue[NodeCommand] = queue.Queue()
        self._handled: OrderedDict[str, CommandResult | None] = OrderedDict()  # None = still being handled
        self._results: list[CommandResult] = []
        for folder in (cfg.work_dir, cfg.outbox_dir):
            folder.mkdir(parents=True, exist_ok=True)

    # ── Commands from the heartbeat ──
    def receive(self, commands: list[NodeCommand]) -> None:
        """The dispatcher may send a command twice. It is carried out once and confirmed again."""
        with self._lock:
            for command in commands:
                if command.command_id in self._handled:
                    if (result := self._handled[command.command_id]) is not None:
                        self._results.append(result)
                    continue
                self._handled[command.command_id] = None
                if len(self._handled) > REMEMBERED_COMMANDS:
                    self._handled.popitem(last=False)
                self._commands.put(command)

    def pending_results(self) -> list[CommandResult]:
        with self._lock:
            return list(self._results)

    def results_delivered(self, delivered: list[CommandResult]) -> None:
        with self._lock:
            self._results = self._results[len(delivered) :]

    def _handle(self, command: NodeCommand) -> None:
        error = None
        try:
            if command.type == CommandType.START:
                self._start(StartJobPayload.model_validate(command.payload))
            elif command.type == CommandType.ABORT:
                self.abort(command.attempt_id, command.payload.get("reason", ""))
            elif command.type == CommandType.PAUSE:
                self._set_manual_pause(command.attempt_id, True)
            elif command.type == CommandType.RESUME:
                self._set_manual_pause(command.attempt_id, False)
        except StartRefused as e:
            error = str(e)
        except Exception as e:
            logger.exception("Command %s failed", command.type.value)
            error = f"{type(e).__name__}: {e}"
        if error:
            logger.warning("%s of %s refused: %s", command.type.value, command.attempt_id, error)
        with self._lock:
            result = CommandResult(command_id=command.command_id, ok=error is None, error=error)
            self._handled[command.command_id] = result
            self._results.append(result)
        self.on_change()

    # ── What the other threads ask ──
    def report(self) -> AttemptReport | None:
        """The current attempt, as the heartbeat tells the dispatcher."""
        with self._lock:
            attempt = self.current
            if attempt is None:
                return None
            report = AttemptReport(attempt_id=attempt.attempt_id, job_id=attempt.job_id, status="STARTING")
            if attempt.result is not None:
                report.status = "UPLOADING"
                report.active_seconds = attempt.result.metrics.active_seconds
                report.pause_count = attempt.result.metrics.pause_count
            elif attempt.runner and attempt.runner.pid:
                report.active_seconds = attempt.runner.active_seconds()
                report.pause_count = attempt.runner.controller.metrics.pause_count
                report.manual_pause = attempt.manual_pause
                if attempt.runner.is_paused:
                    report.status = "PAUSED"
                    report.paused_since = attempt.paused_at + self.clock_offset()
                else:
                    report.status = "RUNNING"
            return report

    def job_pids(self) -> set[int]:
        with self._lock:
            runner = self.current.runner if self.current else None
        return runner.job_pids() if runner else set()

    # ── Pausing ──
    def is_running(self) -> bool:
        """A job is using the CPU right now."""
        with self._lock:
            attempt = self.current
            return bool(
                attempt and attempt.runner and attempt.runner.job_pids() and not attempt.runner.is_paused
            )

    def paused_attempt(self) -> Attempt | None:
        with self._lock:
            attempt = self.current
            return attempt if attempt and attempt.runner and attempt.runner.is_paused else None

    def pause(self) -> bool:
        with self._lock:
            attempt = self.current
            if not (attempt and attempt.runner and attempt.runner.pause()):
                return False
            attempt.paused_at = time.time()
        self.on_change()
        return True

    def resume(self) -> bool:
        with self._lock:
            attempt = self.current
            if not (attempt and attempt.runner and attempt.runner.resume()):
                return False
            attempt.paused_at = None
        self.on_change()
        return True

    def _set_manual_pause(self, attempt_id: str | None, paused: bool) -> None:
        """A pause by hand lasts until a resume by hand; the kill switch won't end it."""
        with self._lock:
            if self.current is None or self.current.attempt_id != attempt_id:
                raise StartRefused("not_running")
            self.current.manual_pause = paused
            self.pause() if paused else self.resume()

    # ── The worker's own thread ──
    def step(self, wait_sec: float = 0.5) -> None:
        try:
            self._handle(self._commands.get(timeout=wait_sec))
            return
        except queue.Empty:
            pass
        attempt = self.current
        if attempt is None:
            return
        if attempt.result is not None:
            self._finish(attempt)
        elif attempt.runner and time.monotonic() >= attempt.next_log_at:
            attempt.next_log_at = time.monotonic() + LOG_INTERVAL_SEC
            self._send_logs(attempt)

    def _start(self, payload: StartJobPayload) -> None:
        with self._lock:
            if not self.cfg.accepting_jobs:
                raise StartRefused("not_accepting")
            if self.current is not None:
                raise StartRefused("busy")
            if self.host_state() != "IDLE":
                raise StartRefused("host_active")
            attempt = self.current = Attempt(payload.attempt_id, payload.job_id)
        bundle = self.cfg.work_dir / f"{payload.attempt_id}.zip"
        try:
            self.client.download_bundle(payload.bundle_path, bundle, payload.bundle_sha256)
            runner = JobRunner(self.cfg.work_dir, max_job_cores=self.cfg.max_job_cores or None)
            runner.setup_workspace(bundle, payload.attempt_id, payload.job_id)
        except Exception as e:
            self._clear(attempt)
            if isinstance(e, BundleIntegrityError):
                raise StartRefused("bundle_integrity") from e
            if isinstance(e, DispatcherUnavailable | RequestRejected):
                raise StartRefused("download_failed") from e
            raise
        finally:
            bundle.unlink(missing_ok=True)

        def on_complete(result: JobResult) -> None:
            attempt.ended_at = time.time()
            attempt.result = result

        with self._lock:
            attempt.runner = runner
            runner.run_async(on_complete=on_complete, active_timeout_sec=payload.active_timeout_sec)
        self._keep_awake(runner)
        logger.info("Started %s (%s)", payload.attempt_id, payload.manifest.job_name)

    def _keep_awake(self, runner: JobRunner) -> None:
        deadline = time.monotonic() + 2.0
        while runner.pid is None and time.monotonic() < deadline:
            time.sleep(0.02)
        if runner.pid:
            self.power.acquire(runner.pid)

    def abort(self, attempt_id: str | None, reason: str) -> None:
        """Stops the job and forgets it. Harmless if this laptop isn't running that attempt."""
        with self._lock:
            attempt = self.current
            if attempt is None or attempt.attempt_id != attempt_id:
                return
            attempt.aborted = True
        logger.info("Stopping %s (%s)", attempt_id, reason)
        if attempt.runner and attempt.result is None:
            attempt.runner.cancel()
            attempt.runner.wait(timeout=10)
        shutil.rmtree(self.cfg.outbox_dir / attempt.attempt_id, ignore_errors=True)
        self._clear(attempt)

    def _clear(self, attempt: Attempt) -> None:
        self.power.release()
        with self._lock:
            if self.current is attempt:
                self.current = None
        self._delete_old_workspaces()
        self.on_change()

    def stop(self) -> None:
        """The agent is closing. The dispatcher gives the job to another laptop."""
        with self._lock:
            attempt = self.current
        if attempt and attempt.runner and attempt.result is None:
            attempt.aborted = True
            attempt.runner.cancel()
            attempt.runner.wait(timeout=5)
        self.power.release()

    # ── Logs and results ──
    def _send_logs(self, attempt: Attempt) -> bool:
        """Sends what the job printed since last time. Returns False if some is left for later."""
        path = attempt.runner.workspace_dir / "combined.log"
        if not path.exists():
            return True
        try:
            while True:
                with open(path, "rb") as f:
                    f.seek(attempt.log_offset)
                    text = _whole_lines_or_chars(f.read(LOG_CHUNK_BYTES))
                if not text:
                    return True
                attempt.log_offset = self.client.post_logs(attempt.attempt_id, attempt.log_offset, text)
        except DispatcherUnavailable:
            return False
        except RequestRejected as e:
            logger.warning("Logs of %s were not accepted: %s", attempt.attempt_id, e)
            return True

    def _finish(self, attempt: Attempt) -> None:
        """The job has ended: send the rest of its logs, then its result, retrying for up to a day."""
        self.power.release()
        if time.monotonic() < attempt.next_upload_at:
            return
        if not attempt.in_outbox:
            self._move_to_outbox(attempt)
        if attempt.runner and not self._send_logs(attempt):
            self._retry_later(attempt)
            return
        folder = self.cfg.outbox_dir / attempt.attempt_id
        bundle = folder / "result_bundle.zip"
        try:
            self.client.post_result(attempt.attempt_id, attempt.result, bundle if bundle.exists() else None)
            logger.info("Result of %s delivered: %s", attempt.attempt_id, attempt.result.status.value)
        except StaleAttemptError:
            logger.info("Result of %s discarded: the job has moved on", attempt.attempt_id)
        except DispatcherUnavailable:
            self._retry_later(attempt)
            return
        except RequestRejected as e:
            if e.status_code in (401, 403):  # a wrong token can be corrected
                self._retry_later(attempt)
                return
            if bundle.exists():  # for example too large: at least report that the job failed
                bundle.unlink()
                attempt.result.status = JobStatus.FAILED
                attempt.result.error_message = f"The result was not accepted: {e}"
                self._write_result(attempt)
                return
            logger.error("Result of %s was not accepted: %s", attempt.attempt_id, e)
        shutil.rmtree(folder, ignore_errors=True)
        self._clear(attempt)

    def _retry_later(self, attempt: Attempt) -> None:
        if time.time() - attempt.ended_at > GIVE_UP_UPLOADING_SEC:
            logger.error("Giving up on the result of %s", attempt.attempt_id)
            shutil.rmtree(self.cfg.outbox_dir / attempt.attempt_id, ignore_errors=True)
            self._clear(attempt)
            return
        attempt.next_upload_at = time.monotonic() + attempt.retry_sec
        attempt.retry_sec = min(attempt.retry_sec * 2, LAST_RETRY_SEC)

    def _move_to_outbox(self, attempt: Attempt) -> None:
        """From here on the result survives a restart of the agent."""
        folder = self.cfg.outbox_dir / attempt.attempt_id
        folder.mkdir(parents=True, exist_ok=True)
        workspace = attempt.runner.workspace_dir
        if (workspace / "result_bundle.zip").exists():
            shutil.move(workspace / "result_bundle.zip", folder / "result_bundle.zip")
        self._write_result(attempt)
        attempt.in_outbox = True

    def _write_result(self, attempt: Attempt) -> None:
        path = self.cfg.outbox_dir / attempt.attempt_id / "result.json"
        temporary = path.with_suffix(".tmp")
        temporary.write_text(attempt.result.model_dump_json(), encoding="utf-8")
        temporary.replace(path)

    def _delete_old_workspaces(self) -> None:
        busy = self.current.attempt_id if self.current else None
        folders = [p for p in self.cfg.work_dir.iterdir() if p.is_dir() and p.name != busy]
        folders.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for folder in folders[self.cfg.keep_workspaces :]:
            shutil.rmtree(folder, ignore_errors=True)

    # ── After a restart ──
    def recover(self) -> None:
        """Stops jobs a crashed agent left running, and picks up a result it had not delivered."""
        for pid_file in self.cfg.work_dir.glob("*/.pid"):
            _kill_orphan(pid_file)
        for folder in sorted(self.cfg.outbox_dir.iterdir()):
            try:
                result = JobResult.model_validate_json((folder / "result.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                shutil.rmtree(folder, ignore_errors=True)
                continue
            if self.current is None:
                self.current = Attempt(
                    folder.name,
                    result.job_id,
                    result=result,
                    in_outbox=True,
                    ended_at=(folder / "result.json").stat().st_mtime,
                )


def _whole_lines_or_chars(data: bytes) -> str:
    """Never sends half of a multi-byte character."""
    if len(data) == LOG_CHUNK_BYTES and b"\n" in data:
        data = data[: data.rfind(b"\n") + 1]
    return data.decode("utf-8", errors="ignore")


def _kill_orphan(pid_file: Path) -> None:
    """Checks the start time too, because the number may belong to another program by now."""
    try:
        saved = json.loads(pid_file.read_text(encoding="utf-8"))
        process = psutil.Process(saved["pid"])
        if abs(process.create_time() - saved["create_time"]) < 1.0:
            logger.warning("Stopping a job left over from an earlier run (PID %s)", saved["pid"])
            for child in process.children(recursive=True):
                child.kill()
            process.kill()
    except (OSError, ValueError, KeyError, psutil.Error):
        pass  # already gone
    pid_file.unlink(missing_ok=True)
