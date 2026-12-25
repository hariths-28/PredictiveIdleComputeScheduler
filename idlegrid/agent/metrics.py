"""Measures the laptop and decides whether its owner is using it (PRD 10.1.5)."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import psutil

from idlegrid.agent.config import AgentConfig
from idlegrid.agent.idle import IdleDetector, get_idle_detector

MB = 1024 * 1024


@dataclass(frozen=True)
class Sample:
    """One measurement. `host_state` holds a HostState value: ACTIVE, BUSY, IDLE or UNKNOWN."""

    timestamp: float
    host_state: str
    cpu_percent: float
    host_cpu_percent: float  # without our own job
    cpu_count: int
    ram_percent: float
    ram_available_mb: float
    ram_total_mb: float
    disk_free_gb: float
    user_inactivity_sec: float | None  # None = could not be read, which is not "active now"
    input_method: str
    input_precision: str
    on_ac_power: bool | None  # None = no battery, or unknown
    battery_percent: float | None


def decide_host_state(
    cfg: AgentConfig, precision: str, inactivity_sec: float | None, mean_host_cpu: float, ram_percent: float
) -> str:
    """The first rule that matches wins. In dedicated mode there is no owner whose input matters."""
    if not cfg.dedicated_mode:
        if precision == "NONE" or inactivity_sec is None:
            return "UNKNOWN"
        if inactivity_sec < cfg.idle_threshold_sec:
            return "ACTIVE"
    if mean_host_cpu > cfg.host_busy_cpu_percent or ram_percent > cfg.host_busy_ram_percent:
        return "BUSY"
    return "IDLE"


def read_power() -> tuple[bool | None, float | None]:
    """(plugged in, battery percent)"""
    try:
        battery = psutil.sensors_battery()
    except (AttributeError, OSError, psutil.Error):
        battery = None
    if battery is None:
        return None, None
    return battery.power_plugged, round(battery.percent, 1)


class MetricsCollector:
    """Use one collector per thread: CPU use is measured since its previous collect()."""

    def __init__(self, cfg: AgentConfig, detector: IdleDetector | None = None):
        self.cfg = cfg
        self.detector = detector or get_idle_detector()
        self._recent_host_cpu: deque[float] = deque(maxlen=3)
        self._job_cpu_sec: dict[int, float] = {}
        self._measured_at = time.monotonic()
        psutil.cpu_percent(interval=None)

    def collect(self, job_pids: Iterable[int] = ()) -> Sample:
        cpu = psutil.cpu_percent(interval=None)
        cpu_count = psutil.cpu_count(logical=True) or 1
        host_cpu = max(0.0, cpu - self._job_cpu_percent(job_pids) / cpu_count)
        self._recent_host_cpu.append(host_cpu)
        memory = psutil.virtual_memory()
        inactivity = self.detector.seconds_since_input()
        on_ac_power, battery_percent = read_power()
        return Sample(
            timestamp=round(time.time(), 3),
            host_state=decide_host_state(
                self.cfg,
                self.detector.precision,
                inactivity,
                sum(self._recent_host_cpu) / len(self._recent_host_cpu),
                memory.percent,
            ),
            cpu_percent=cpu,
            host_cpu_percent=round(host_cpu, 1),
            cpu_count=cpu_count,
            ram_percent=memory.percent,
            ram_available_mb=round(memory.available / MB, 1),
            ram_total_mb=round(memory.total / MB, 1),
            disk_free_gb=round(psutil.disk_usage(Path.home().anchor).free / 1024**3, 1),
            user_inactivity_sec=inactivity,
            input_method=self.detector.method,
            input_precision=self.detector.precision,
            on_ac_power=on_ac_power,
            battery_percent=battery_percent,
        )

    def _job_cpu_percent(self, job_pids: Iterable[int]) -> float:
        """CPU used by our job since the last call; 100 means one full core."""
        now = time.monotonic()
        elapsed, self._measured_at = now - self._measured_at, now
        totals = {}
        for pid in job_pids:
            try:
                times = psutil.Process(pid).cpu_times()
            except psutil.Error:
                continue  # that process has just ended
            totals[pid] = times.user + times.system
        used = sum(max(0.0, total - self._job_cpu_sec.get(pid, 0.0)) for pid, total in totals.items())
        self._job_cpu_sec = totals
        return 100 * used / elapsed if elapsed > 0 else 0.0
