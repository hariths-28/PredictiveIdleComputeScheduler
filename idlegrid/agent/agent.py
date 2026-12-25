"""The agent: four small loops, each in its own thread (PRD 10.1.4).

heartbeat    every 5 s     measure the laptop, report to the dispatcher, collect commands
kill switch  every 0.25 s  pause the job when the owner returns, resume it when they leave
usage        every 15 s    write a row to the usage CSV; every 60 s upload new rows
worker       twice a second  start jobs, send logs, upload results
"""

from __future__ import annotations

import logging
import signal
import socket
import threading
import time
from collections.abc import Callable
from pathlib import Path

from idlegrid.agent.capabilities import read_capabilities
from idlegrid.agent.client import DispatcherClient, DispatcherUnavailable, RequestRejected
from idlegrid.agent.config import AgentConfig, config_path, read_settings
from idlegrid.agent.idle import IdleDetector, get_idle_detector
from idlegrid.agent.killswitch import KillSwitch
from idlegrid.agent.locks import FileLock
from idlegrid.agent.metrics import MetricsCollector, Sample
from idlegrid.agent.perf import measure_perf_score
from idlegrid.agent.power import can_prevent_sleep
from idlegrid.agent.usage_logger import UsageLogger, usage_lock
from idlegrid.agent.usage_uploader import UsageUploader
from idlegrid.agent.worker import Worker
from idlegrid.common.models import Heartbeat, NodeMetrics, PowerInfo, SharingPrefs

logger = logging.getLogger("idlegrid.agent")

WARN_EVERY_SEC = 60.0
MIN_HEARTBEAT_GAP_SEC = 0.5


class NodeAgent:
    def __init__(
        self,
        cfg: AgentConfig,
        detector: IdleDetector | None = None,
        perf_score: float | None = None,
        settings_file: Path | None = None,
        hostname: str | None = None,
    ):
        self.cfg = cfg
        self.detector = detector or get_idle_detector()
        self.hostname = hostname or socket.gethostname()
        self.settings_file = settings_file or config_path(cfg.data_dir)
        self.client = DispatcherClient(cfg.dispatcher_url, cfg.token)
        self.worker = Worker(
            cfg,
            self.client,
            host_state=lambda: self.latest_sample.host_state if self.latest_sample else "UNKNOWN",
            clock_offset=lambda: self.clock_offset,
            on_change=lambda: self._heartbeat_now.set(),
        )
        self.kill_switch = KillSwitch(
            cfg,
            self.detector,
            self.worker,
            latest_sample=lambda: self.latest_sample,
            dispatcher_silent_sec=lambda: time.monotonic() - self._last_contact,
        )
        self.uploader = UsageUploader(cfg.usage_dir, cfg.node_id, self.client)
        self.perf_score = perf_score
        self.latest_sample: Sample | None = None
        self.clock_offset = 0.0
        self.heartbeat_interval_sec = cfg.heartbeat_interval_sec
        self._capabilities = None
        self._last_contact = time.monotonic()
        self._registered = False
        self._warned_at = float("-inf")
        self._heartbeat_now = threading.Event()
        self._stopping = threading.Event()
        self._threads: list[threading.Thread] = []
        self._instance_lock = FileLock(cfg.data_dir / "agent.lock")

    # ── Starting and stopping ──
    def start(self) -> bool:
        """Starts the four threads and returns. False if an agent is already running on this laptop."""
        if not self._instance_lock.acquire():
            logger.error("An agent is already running on this laptop")
            return False
        self.worker.recover()
        if self.perf_score is None:
            logger.info("Measuring this laptop's speed (about 5 seconds)...")
            self.perf_score = measure_perf_score()
        self._capabilities = read_capabilities(self.cfg, self.detector, self.perf_score, can_prevent_sleep())
        logger.info("Agent %s started, reporting to %s", self.cfg.node_id, self.cfg.dispatcher_url)
        if self.detector.precision == "NONE" and not self.cfg.dedicated_mode:
            logger.warning("Keyboard and mouse activity can't be read here, so this laptop gets no jobs")
        for name, loop in (
            ("heartbeat", self._heartbeat_loop),
            ("killswitch", self._kill_switch_loop),
            ("usage", self._usage_loop),
            ("worker", self._worker_loop),
        ):
            thread = threading.Thread(target=loop, name=f"{name}-{self.cfg.node_id}", daemon=True)
            thread.start()
            self._threads.append(thread)
        return True

    def stop(self) -> None:
        self._stopping.set()
        self._heartbeat_now.set()
        self.worker.stop()
        for thread in self._threads:
            thread.join(timeout=5)
        self._instance_lock.release()

    def run_forever(self) -> bool:
        """Runs until Ctrl+C or until the system asks us to stop."""
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda *_: self._stopping.set())
        if not self.start():
            return False
        while not self._stopping.wait(0.5):
            pass
        logger.info("Stopping...")
        self.stop()
        return True

    def _guard(self, step: Callable[[], None]) -> None:
        """One failed round is logged and the loop goes on; a thread must never die."""
        try:
            step()
        except Exception:
            logger.exception("Unexpected error in %s", threading.current_thread().name)
            self._stopping.wait(1.0)

    # ── The four loops ──
    def _kill_switch_loop(self) -> None:
        while not self._stopping.wait(self.cfg.killswitch_poll_sec):
            self._guard(self.kill_switch.step)

    def _worker_loop(self) -> None:
        while not self._stopping.is_set():
            self._guard(self.worker.step)

    def _heartbeat_loop(self) -> None:
        collector = MetricsCollector(self.cfg, self.detector)
        while not self._stopping.is_set():
            self._heartbeat_now.clear()
            self._guard(lambda: self.heartbeat_once(collector))
            if self._heartbeat_now.wait(self.heartbeat_interval_sec):
                self._stopping.wait(MIN_HEARTBEAT_GAP_SEC)

    def _usage_loop(self) -> None:
        usage_logger = UsageLogger(self.cfg, collector=MetricsCollector(self.cfg, self.detector))
        lock = usage_lock(self.cfg.usage_dir)
        owns_log = False
        next_upload = 0.0
        while not self._stopping.is_set():
            # A separate `log-only` logger may be writing the rows already; then we only upload them.
            owns_log = owns_log or lock.acquire()
            if owns_log:
                self._guard(lambda: self._log_usage(usage_logger))
            # Rows are accepted only from a laptop the dispatcher already knows from a heartbeat.
            if self._registered and time.monotonic() >= next_upload:
                next_upload = time.monotonic() + self.cfg.usage_upload_interval_sec
                self._guard(self.upload_usage)
            self._stopping.wait(self.cfg.usage_interval_sec)
        lock.release()

    # ── One round of each ──
    def _log_usage(self, usage_logger: UsageLogger) -> None:
        sample = usage_logger.collector.collect(self.worker.job_pids())
        usage_logger.log_sample(sample, job_running=self.worker.is_running())

    def upload_usage(self) -> None:
        try:
            self.uploader.upload_pending()
        except DispatcherUnavailable:
            pass  # the heartbeat already warns about this; the rows stay in the CSV until later
        except RequestRejected as e:
            logger.warning("Usage rows were not accepted: %s", e)

    def heartbeat_once(self, collector: MetricsCollector) -> None:
        self._read_owner_switch()
        sample = self.latest_sample = collector.collect(self.worker.job_pids())
        results = self.worker.pending_results()
        heartbeat = Heartbeat(
            node_id=self.cfg.node_id,
            hostname=self.hostname,
            sent_at=time.time(),
            host_state=sample.host_state,
            metrics=NodeMetrics(
                cpu_percent=sample.cpu_percent,
                host_cpu_percent=sample.host_cpu_percent,
                cpu_count=sample.cpu_count,
                ram_percent=sample.ram_percent,
                ram_available_mb=sample.ram_available_mb,
                ram_total_mb=sample.ram_total_mb,
                disk_free_gb=sample.disk_free_gb,
                user_inactivity_sec=sample.user_inactivity_sec,
            ),
            power=PowerInfo(on_ac_power=sample.on_ac_power, battery_percent=sample.battery_percent),
            capabilities=self._capabilities,
            sharing=SharingPrefs(
                accepting_jobs=self.cfg.accepting_jobs,
                require_ac_power=self.cfg.require_ac_power,
                dedicated_mode=self.cfg.dedicated_mode,
            ),
            current_attempt=self.worker.report(),
            command_results=results,
        )
        try:
            response = self.client.heartbeat(heartbeat)
        except (DispatcherUnavailable, RequestRejected) as e:
            if time.monotonic() - self._warned_at > WARN_EVERY_SEC:
                self._warned_at = time.monotonic()
                logger.warning("Heartbeat failed, will keep trying: %s", e)
            return
        self._last_contact = time.monotonic()
        self._registered = True
        self.worker.results_delivered(results)
        self.clock_offset = response.server_time - time.time()
        self.heartbeat_interval_sec = response.heartbeat_interval_sec
        overrides = response.config_overrides
        if overrides.migrate_after_sec is not None:
            self.cfg.migrate_after_sec = overrides.migrate_after_sec
        if overrides.resume_after_idle_sec is not None:
            self.cfg.resume_after_idle_sec = overrides.resume_after_idle_sec
        self.worker.receive(response.commands)

    def _read_owner_switch(self) -> None:
        """`idlegrid-agent disable` changes the file; a running agent notices here."""
        try:
            settings = read_settings(self.settings_file)
        except (OSError, ValueError) as e:
            logger.warning("Can't read %s: %s", self.settings_file, e)
            return
        self.cfg.accepting_jobs = settings.get("accepting_jobs", self.cfg.accepting_jobs)
