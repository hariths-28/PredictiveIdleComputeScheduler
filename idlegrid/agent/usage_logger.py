"""
Usage logger: one row every 15 s in ~/.idlegrid/usage/YYYY-MM-DD.csv (UTC date).

The columns are frozen by PRD Appendix D. This module needs only psutil, so it can run on a
laptop without the rest of the project's dependencies.
"""

import csv
import logging
import time
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Optional, Union

from idlegrid import __version__
from idlegrid.agent.config import NodeConfig
from idlegrid.agent.metrics import MetricsCollector

logger = logging.getLogger("NodeAgent.UsageLogger")

DEFAULT_USAGE_DIR = Path.home() / ".idlegrid" / "usage"
USAGE_INTERVAL_SEC = 15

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

# Host state rules of PRD section 10.1.5. The oracle assumes the same 120 s idle threshold
# (idlegrid.oracle.availability.IDLE_THRESHOLD_SEC), so these are not the heartbeat's thresholds.
IDLE_THRESHOLD_SEC = 120.0
HOST_BUSY_CPU_PERCENT = 40.0
HOST_BUSY_RAM_PERCENT = 92.0


def host_state(inactivity_sec: Optional[float], mean_cpu: float, ram_percent: float) -> str:
    """Returns the contract HostState value for one sample."""
    if inactivity_sec is None:
        return "UNKNOWN"
    if inactivity_sec < IDLE_THRESHOLD_SEC:
        return "ACTIVE"
    if mean_cpu > HOST_BUSY_CPU_PERCENT or ram_percent > HOST_BUSY_RAM_PERCENT:
        return "BUSY"
    return "IDLE"


class UsageLogger:
    """
    Harvests hardware and user telemetry every N seconds (default: 15s)
    and flushes it to a daily CSV file for ML model training.
    """

    def __init__(
        self,
        config: NodeConfig,
        usage_dir: Optional[Union[str, Path]] = None,
        collector: Optional[MetricsCollector] = None,
        log_interval: float = USAGE_INTERVAL_SEC,
    ):
        self.config = config
        self.usage_dir = Path(usage_dir or config.usage_dir or DEFAULT_USAGE_DIR).expanduser()
        self.collector = collector or MetricsCollector(config)
        self.log_interval = log_interval
        self._recent_cpu = deque(maxlen=3)
        self._running = False

    def log_snapshot(self, metrics_data: Optional[dict] = None) -> dict:
        """
        Appends one row and returns it. Pass metrics_data if a sample was just collected:
        collecting twice in a row makes psutil report a meaningless CPU value.
        """
        data = metrics_data or self.collector.collect()
        m = data["metrics"]
        now = datetime.fromtimestamp(data["timestamp"], UTC)
        self._recent_cpu.append(m["cpu_usage_percent"])
        on_ac = m["on_ac_power"]

        row = {
            "ts_utc": now.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "tz_offset_min": int(now.astimezone().utcoffset().total_seconds() // 60),
            "node_id": self.config.node_id,
            "cpu_percent": m["cpu_usage_percent"],
            "host_cpu_percent": m["cpu_usage_percent"],  # the agent runs no jobs in Phase 0
            "ram_percent": m["ram_usage_percent"],
            "user_inactivity_sec": m["user_inactivity_sec"],  # None is written as an empty field
            "input_method": m["input_method"],
            "input_precision": m["input_precision"],
            "host_state": host_state(
                m["user_inactivity_sec"],
                sum(self._recent_cpu) / len(self._recent_cpu),
                m["ram_usage_percent"],
            ),
            "on_ac_power": None if on_ac is None else int(on_ac),
            "battery_percent": m["battery_percent"],
            "job_running": 0,
            "agent_version": __version__,
        }

        self.usage_dir.mkdir(parents=True, exist_ok=True)
        path = self.usage_dir / f"{now:%Y-%m-%d}.csv"
        with open(path, mode="a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_HEADER, lineterminator="\n")
            if f.tell() == 0:
                writer.writeheader()
            writer.writerow(row)
        return row

    def start(self):
        """Runs the logging loop until stop() or Ctrl+C."""
        self._running = True
        logger.info(f"Logging usage every {self.log_interval}s to {self.usage_dir}")

        count = 0
        next_sample = time.monotonic()
        try:
            while self._running:
                try:
                    row = self.log_snapshot()
                    count += 1
                    if count == 1 or count % 20 == 0:
                        logger.info(
                            f"{count} rows logged. State: {row['host_state']} "
                            f"(inactivity: {row['user_inactivity_sec']}s, method: {row['input_method']})"
                        )
                except Exception as e:
                    # A full disk or a locked file must not end weeks of logging.
                    logger.error(f"Could not log this sample: {e}")

                # Fixed schedule, but never try to catch up on samples missed during sleep.
                next_sample = max(next_sample + self.log_interval, time.monotonic())
                while self._running and (left := next_sample - time.monotonic()) > 0:
                    time.sleep(min(0.5, left))
        except KeyboardInterrupt:
            logger.info("Logging loop interrupted by user.")
        self._running = False

    def stop(self):
        """Halts the logging loop."""
        self._running = False
