"""The kill switch: the owner comes back, the job stops at once (PRD 10.1.11).

Checked four times a second. It acts on this laptop alone and never waits for the network, so it
works just as fast when the dispatcher can't be reached.
"""

from __future__ import annotations

import csv
import logging
import time
from collections.abc import Callable

from idlegrid.agent.config import AgentConfig
from idlegrid.agent.idle import IdleDetector
from idlegrid.agent.metrics import Sample
from idlegrid.agent.worker import Worker
from idlegrid.common.timeutil import iso_utc

logger = logging.getLogger("idlegrid.agent.killswitch")

OFFLINE_GRACE_SEC = 60.0


class KillSwitch:
    def __init__(
        self,
        cfg: AgentConfig,
        detector: IdleDetector,
        worker: Worker,
        latest_sample: Callable[[], Sample | None],
        dispatcher_silent_sec: Callable[[], float] = lambda: 0.0,
    ):
        self.cfg = cfg
        self.detector = detector
        self.worker = worker
        self.latest_sample = latest_sample
        self.dispatcher_silent_sec = dispatcher_silent_sec
        self.latency_file = cfg.metrics_dir / "pause_latency.csv"

    def reason_to_pause(self, inactivity_sec: float | None) -> str | None:
        """Why the job may not run right now, or None."""
        cfg, sample = self.cfg, self.latest_sample()
        if (
            not cfg.dedicated_mode
            and inactivity_sec is not None
            and inactivity_sec < cfg.pause_if_inactivity_below_sec
        ):
            return "owner input"
        if not cfg.accepting_jobs:
            return "sharing switched off"
        if sample is not None:
            if sample.host_state == "UNKNOWN":
                return "input can't be read"
            if cfg.pause_on_host_busy and sample.host_state == "BUSY":
                return "owner's programs are busy"
            if cfg.require_ac_power and sample.on_ac_power is False:
                return "on battery"
        return None

    def step(self) -> None:
        if self.worker.is_running():
            inactivity = self.detector.seconds_since_input()
            if reason := self.reason_to_pause(inactivity):
                self._pause(reason, inactivity)
        elif attempt := self.worker.paused_attempt():
            paused_for = time.time() - attempt.paused_at
            limit = self.cfg.migrate_after_sec + OFFLINE_GRACE_SEC
            if paused_for > limit and self.dispatcher_silent_sec() > limit:
                # Nobody can tell us to stop, but by now the job has been given to another laptop.
                self.worker.abort(attempt.attempt_id, "aborted_offline")
            elif not attempt.manual_pause and self._owner_is_away():
                self.worker.resume()

    def _owner_is_away(self) -> bool:
        inactivity = self.detector.seconds_since_input()
        if self.reason_to_pause(inactivity):
            return False
        if self.cfg.dedicated_mode:
            return True
        return inactivity is not None and inactivity >= self.cfg.resume_after_idle_sec

    def _pause(self, reason: str, inactivity: float | None) -> None:
        started = time.monotonic()
        if not self.worker.pause():
            return
        took = time.monotonic() - started
        logger.info("Job paused in %.0f ms: %s", took * 1000, reason)
        if reason == "owner input":
            self._record_latency((inactivity or 0.0) + took)

    def _record_latency(self, latency_sec: float) -> None:
        """From the owner's input to the job standing still: the pause-latency result in the paper."""
        self.latency_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.latency_file, "a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, lineterminator="\n")
            if f.tell() == 0:
                writer.writerow(["ts_utc", "latency_sec", "method"])
            writer.writerow([iso_utc(time.time()), round(latency_sec, 3), self.detector.method])
