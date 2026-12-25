"""Keeps the laptop from falling asleep while a job runs, but only when plugged in (PRD 5.4)."""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
import threading

from idlegrid.agent.metrics import read_power

logger = logging.getLogger("idlegrid.agent.power")

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def sleep_command(job_pid: int) -> list[str] | None:
    """The command that keeps this computer awake for as long as it runs. Not used on Windows."""
    if sys.platform == "darwin" and shutil.which("caffeinate"):
        return ["caffeinate", "-i", "-w", str(job_pid)]
    if sys.platform.startswith("linux") and shutil.which("systemd-inhibit"):
        reason = ["--who=idlegrid", "--why=job running", "--mode=block"]
        return ["systemd-inhibit", "--what=sleep:idle", *reason, "sleep", "infinity"]
    return None


def can_prevent_sleep() -> bool:
    return sys.platform == "win32" or sleep_command(0) is not None


class PowerGuard:
    def __init__(self) -> None:
        self._process: subprocess.Popen | None = None
        self._released: threading.Event | None = None

    def acquire(self, job_pid: int) -> None:
        """Does nothing on battery, or if it is already keeping the laptop awake."""
        if self._process or self._released or read_power()[0] is False:
            return
        if sys.platform == "win32":
            self._released = threading.Event()
            threading.Thread(target=self._hold_windows, args=(self._released,), daemon=True).start()
        elif command := sleep_command(job_pid):
            try:
                self._process = subprocess.Popen(
                    command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
                )
            except OSError as e:
                logger.warning("Can't keep the laptop awake: %s", e)

    @staticmethod
    def _hold_windows(released: threading.Event) -> None:
        """Windows ties the request to the thread that made it, so this thread waits until release()."""
        import ctypes

        set_state = ctypes.windll.kernel32.SetThreadExecutionState
        set_state.argtypes = [ctypes.c_uint32]
        set_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        released.wait()
        set_state(ES_CONTINUOUS)

    def release(self) -> None:
        if self._released:
            self._released.set()
            self._released = None
        if self._process:
            self._process.terminate()
            self._process.wait()
            self._process = None
