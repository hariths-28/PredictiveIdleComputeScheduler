"""Usage logger: one row every 15 s in ~/.idlegrid/usage/YYYY-MM-DD.csv (UTC date).

The columns are frozen by PRD Appendix D. This module needs only psutil, so it can run on a
laptop without the rest of the project's dependencies.
"""

from __future__ import annotations

import csv
import logging
import time
from datetime import UTC, datetime
from pathlib import Path

from idlegrid import __version__
from idlegrid.agent.config import AgentConfig
from idlegrid.agent.locks import FileLock
from idlegrid.agent.metrics import MetricsCollector, Sample

logger = logging.getLogger("idlegrid.agent.usage")

CSV_HEADER = [
    "ts_utc",
    "tz_offset_min",
    "node_id",
    "cpu_percent",
    "host_cpu_percent",
    "ram_percent",
    "user_inactivity_sec",
    "input_method",
    "input_precision",
    "host_state",
    "on_ac_power",
    "battery_percent",
    "job_running",
    "agent_version",
]


def usage_lock(usage_dir: Path) -> FileLock:
    """Whoever holds this writes the rows, so the agent and a separate logger never double them."""
    return FileLock(usage_dir / ".logger.lock")


class UsageLogger:
    """Appends hardware and activity samples to a daily CSV file, for training the predictor."""

    def __init__(
        self, cfg: AgentConfig, usage_dir: Path | None = None, collector: MetricsCollector | None = None
    ):
        self.cfg = cfg
        self.usage_dir = Path(usage_dir or cfg.usage_dir).expanduser()
        self.collector = collector or MetricsCollector(cfg)
        self._running = False

    def log_sample(self, sample: Sample | None = None, job_running: bool = False) -> dict:
        """Appends one row and returns it."""
        s = sample or self.collector.collect()
        now = datetime.fromtimestamp(s.timestamp, UTC)
        row = {
            "ts_utc": now.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "tz_offset_min": int(now.astimezone().utcoffset().total_seconds() // 60),
            "node_id": self.cfg.node_id,
            "cpu_percent": s.cpu_percent,
            "host_cpu_percent": s.host_cpu_percent,
            "ram_percent": s.ram_percent,
            "user_inactivity_sec": s.user_inactivity_sec,  # None is written as an empty field
            "input_method": s.input_method,
            "input_precision": s.input_precision,
            "host_state": s.host_state,
            "on_ac_power": None if s.on_ac_power is None else int(s.on_ac_power),
            "battery_percent": s.battery_percent,
            "job_running": int(job_running),
            "agent_version": __version__,
        }
        self.usage_dir.mkdir(parents=True, exist_ok=True)
        with open(self.usage_dir / f"{now:%Y-%m-%d}.csv", "a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_HEADER, lineterminator="\n")
            if f.tell() == 0:
                writer.writeheader()
            writer.writerow(row)
        return row

    def start(self) -> bool:
        """Runs the logging loop until stop() or Ctrl+C. Returns False if another logger is running."""
        lock = usage_lock(self.usage_dir)
        if not lock.acquire():
            logger.error("Another usage logger or agent is already logging to %s", self.usage_dir)
            return False
        self._running = True
        interval = self.cfg.usage_interval_sec
        logger.info("Logging usage every %s s to %s", interval, self.usage_dir)
        count = 0
        next_sample = time.monotonic()
        try:
            while self._running:
                try:
                    row = self.log_sample()
                    count += 1
                    if count == 1 or count % 20 == 0:
                        logger.info(
                            "%d rows logged. State: %s (inactivity: %s s, method: %s)",
                            count, row["host_state"], row["user_inactivity_sec"], row["input_method"],
                        )  # fmt: skip
                except Exception as e:
                    # A full disk or a locked file must not end weeks of logging.
                    logger.error("Could not log this sample: %s", e)

                # Fixed schedule, but never try to catch up on samples missed during sleep.
                next_sample = max(next_sample + interval, time.monotonic())
                while self._running and (left := next_sample - time.monotonic()) > 0:
                    time.sleep(min(0.5, left))
        except KeyboardInterrupt:
            logger.info("Logging loop interrupted by user.")
        finally:
            self._running = False
            lock.release()
        return True

    def stop(self) -> None:
        """Halts the logging loop."""
        self._running = False
