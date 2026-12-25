"""How long ago did the owner last touch the keyboard or mouse? (PRD 5.1)

Only the time since the last input is ever read: never which key, where the mouse is, or what is open.
Each operating system answers in its own way, so there is one small class for each.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import shutil
import subprocess
import sys
from typing import Protocol

logger = logging.getLogger("idlegrid.agent.idle")

PROBE_TIMEOUT_SEC = 1.0


class IdleDetector(Protocol):
    method: str
    precision: str  # InputDetection value: "PRECISE", "COARSE" or "NONE"

    def seconds_since_input(self) -> float | None:
        """None means it could not be read this time."""


def _run(command: list[str]) -> str:
    result = subprocess.run(
        command, capture_output=True, text=True, errors="replace", timeout=PROBE_TIMEOUT_SEC, check=True
    )
    return result.stdout


class WindowsDetector:
    method = "win32_getlastinputinfo"
    precision = "PRECISE"

    def __init__(self) -> None:
        class LastInputInfo(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        self._info = LastInputInfo()
        self._info.cbSize = ctypes.sizeof(LastInputInfo)
        self._user32 = ctypes.windll.user32
        self._tick_count = ctypes.windll.kernel32.GetTickCount
        self._tick_count.restype = ctypes.c_uint32

    def seconds_since_input(self) -> float | None:
        if not self._user32.GetLastInputInfo(ctypes.byref(self._info)):
            return None
        return ticks_between(self._info.dwTime, self._tick_count()) / 1000.0


def ticks_between(earlier: int, later: int) -> int:
    """Windows counts milliseconds in 32 bits and starts again at 0 every 49.7 days."""
    return (later - earlier) & 0xFFFFFFFF


class MacQuartzDetector:
    method = "macos_quartz"
    precision = "PRECISE"

    HID_SYSTEM_STATE = 1
    ANY_INPUT_EVENT = 0xFFFFFFFF

    def __init__(self) -> None:
        library = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
        )
        self._seconds = library.CGEventSourceSecondsSinceLastEventType
        self._seconds.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        self._seconds.restype = ctypes.c_double

    def seconds_since_input(self) -> float | None:
        return self._seconds(self.HID_SYSTEM_STATE, self.ANY_INPUT_EVENT)


class CommandDetector:
    """Reads the idle time from the output of a system command."""

    precision = "PRECISE"

    def __init__(self, method: str, command: list[str], pattern: str, units_per_second: float):
        self.method = method
        self.command = command
        self.pattern = re.compile(pattern)
        self.units_per_second = units_per_second

    def seconds_since_input(self) -> float | None:
        match = self.pattern.search(_run(self.command))
        return int(match.group(1)) / self.units_per_second if match else None


class NoDetector:
    """Nothing works on this laptop. It is still listed, but gets no jobs."""

    method = "none"
    precision = "NONE"

    def seconds_since_input(self) -> float | None:
        return None


def mac_ioreg() -> CommandDetector:
    return CommandDetector("macos_ioreg", ["ioreg", "-c", "IOHIDSystem"], r'"HIDIdleTime"\s*=\s*(\d+)', 1e9)


def x11_xprintidle() -> CommandDetector:
    return CommandDetector("x11_xprintidle", ["xprintidle"], r"(\d+)", 1000)


def gnome_mutter() -> CommandDetector:
    target = "org.gnome.Mutter.IdleMonitor"
    command = ["gdbus", "call", "--session", "--dest", target, "--object-path"]
    command += ["/org/gnome/Mutter/IdleMonitor/Core", "--method", f"{target}.GetIdletime"]
    return CommandDetector("gnome_mutter_dbus", command, r"uint64 (\d+)", 1000)


def _candidates() -> list:
    """What to try on this computer, best first."""
    if sys.platform == "win32":
        return [WindowsDetector]
    if sys.platform == "darwin":
        return [MacQuartzDetector, mac_ioreg]
    candidates = []
    # On Wayland, xprintidle sees only input sent to old X11 apps, so its answer would be wrong.
    if os.environ.get("XDG_SESSION_TYPE") != "wayland" and shutil.which("xprintidle"):
        candidates.append(x11_xprintidle)
    if shutil.which("gdbus"):
        candidates.append(gnome_mutter)
    return candidates


class SafeDetector:
    """Wraps a detector so that a failed reading is None instead of an error."""

    def __init__(self, detector: IdleDetector):
        self._detector = detector
        self.method = detector.method
        self.precision = detector.precision

    def seconds_since_input(self) -> float | None:
        try:
            seconds = self._detector.seconds_since_input()
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            logger.debug("Could not read input idle time with %s: %s", self.method, e)
            return None
        return None if seconds is None else round(max(0.0, seconds), 2)


def get_idle_detector() -> IdleDetector:
    """The first method that gives a reading on this computer."""
    for create in _candidates():
        try:
            detector = SafeDetector(create())
        except (OSError, AttributeError) as e:
            logger.debug("%s is not available: %s", create.__name__, e)
            continue
        if detector.seconds_since_input() is not None:
            return detector
    return NoDetector()
