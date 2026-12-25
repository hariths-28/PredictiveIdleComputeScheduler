import logging
import os
import re
import subprocess
import sys
import time
import platform
import psutil
import socket
from typing import NamedTuple, Optional

logger = logging.getLogger("NodeAgent.Metrics")

# Windows idle time detection setup using ctypes
if sys.platform == "win32":
    import ctypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


class IdleReading(NamedTuple):
    """Seconds since the last input, plus how it was measured (PRD section 5.1)."""

    seconds: Optional[float]  # None = could not be read, which is not the same as "active now"
    method: str
    precision: str  # InputDetection value: "PRECISE" or "NONE"


UNREADABLE = IdleReading(None, "none", "NONE")


def read_user_inactivity() -> IdleReading:
    """
    Returns the time since the last user mouse/keyboard input.
    Supports Windows (GetLastInputInfo), macOS (ioreg HIDIdleTime) and Linux on X11 (xprintidle).
    """
    try:
        if sys.platform == "win32":
            lii = LASTINPUTINFO()
            lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
            if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
                # GetTickCount returns milliseconds since system boot
                millis = ctypes.windll.kernel32.GetTickCount() - lii.dwTime
                # Handle tick count wraparound (every ~49.7 days)
                if millis < 0:
                    millis += 2**32
                return IdleReading(round(millis / 1000.0, 2), "win32_getlastinputinfo", "PRECISE")

        elif sys.platform == "darwin":
            output = subprocess.check_output(
                ["ioreg", "-c", "IOHIDSystem"], stderr=subprocess.DEVNULL, timeout=1
            ).decode("utf-8", errors="replace")
            match = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', output)  # nanoseconds
            if match:
                return IdleReading(round(int(match.group(1)) / 1e9, 2), "macos_ioreg", "PRECISE")

        # On Wayland xprintidle only sees input sent to X11 apps, so its reading would be wrong.
        elif sys.platform.startswith("linux") and os.environ.get("XDG_SESSION_TYPE") != "wayland":
            output = subprocess.check_output(["xprintidle"], stderr=subprocess.DEVNULL, timeout=1)
            return IdleReading(round(int(output.strip()) / 1000.0, 2), "x11_xprintidle", "PRECISE")
    except Exception as e:
        logger.debug(f"Could not read user inactivity: {e}")
    return UNREADABLE


def get_battery_info() -> dict:
    """Returns AC power state and battery percentage; None means no battery or unknown."""
    try:
        battery = psutil.sensors_battery()
    except Exception:
        battery = None
    if battery is None:
        return {"on_ac_power": None, "battery_percent": None}
    return {"on_ac_power": battery.power_plugged, "battery_percent": round(battery.percent, 1)}


class MetricsCollector:
    def __init__(self, config):
        self.config = config
        # Prime psutil cpu monitoring
        psutil.cpu_percent(interval=None)

    def collect(self) -> dict:
        """Collects full system hardware metrics and determines idle state."""
        cpu_usage = psutil.cpu_percent(interval=None)
        cpu_count = psutil.cpu_count(logical=True)
        memory_info = psutil.virtual_memory()
        disk_info = psutil.disk_usage("/")
        net_info = psutil.net_io_counters()

        idle = read_user_inactivity()

        # Determine node state
        state = self.determine_node_state(
            cpu_usage=cpu_usage, ram_usage=memory_info.percent, inactivity_sec=idle.seconds
        )

        return {
            "timestamp": round(time.time(), 3),
            "hostname": socket.gethostname(),
            "os": platform.system(),
            "os_release": platform.release(),
            "state": state,
            "metrics": {
                "cpu_usage_percent": cpu_usage,
                "cpu_count": cpu_count,
                "ram_usage_percent": memory_info.percent,
                "ram_available_mb": round(memory_info.available / (1024 * 1024), 2),
                "ram_total_mb": round(memory_info.total / (1024 * 1024), 2),
                "disk_usage_percent": disk_info.percent,
                "disk_free_gb": round(disk_info.free / (1024**3), 2),
                "net_bytes_sent": net_info.bytes_sent,
                "net_bytes_recv": net_info.bytes_recv,
                "user_inactivity_sec": idle.seconds,
                "input_method": idle.method,
                "input_precision": idle.precision,
                **get_battery_info(),
            },
        }

    def determine_node_state(
        self, cpu_usage: float, ram_usage: float, inactivity_sec: Optional[float]
    ) -> str:
        """
        State determination logic:
        - UNKNOWN: If user input cannot be read on this laptop
        - USER_ACTIVE: If user has interacted within user_inactivity_threshold_sec
        - BUSY: If CPU usage or RAM usage exceeds idle thresholds
        - IDLE: System is quiet, low load, and no recent user interaction
        """
        if inactivity_sec is None:
            return "UNKNOWN"

        if inactivity_sec < self.config.user_inactivity_threshold_sec:
            return "USER_ACTIVE"

        if cpu_usage > self.config.cpu_idle_threshold or ram_usage > self.config.ram_idle_threshold:
            return "BUSY"

        return "IDLE"
