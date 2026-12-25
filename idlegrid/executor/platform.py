"""The parts of running a job that differ between Windows, macOS and Linux (PRD 5.3 and 5.5)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys

import psutil

# The only variables a job inherits. Tokens and database URLs must never reach it.
INHERITED_ENV = (
    "PATH",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "TEMP",
    "TMP",
    "TMPDIR",
    "HOME",
    "USERPROFILE",
    "LOCALAPPDATA",
    "APPDATA",
    "LANG",
    "LC_ALL",
)
THREAD_COUNT_ENV = ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")
ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]*$")


def check_job_env(job_env: dict[str, str]) -> None:
    """Raises ValueError if a job tries to set a variable it may not set."""
    for name in job_env:
        if not ENV_NAME.match(name):
            raise ValueError(f"environment variable {name!r} must be in CAPITALS_WITH_UNDERSCORES")
        if name in INHERITED_ENV:
            raise ValueError(f"environment variable {name!r} can't be changed by a job")


def minimal_env(job_env: dict[str, str], max_job_cores: int | None = None) -> dict[str, str]:
    """The complete environment for a job's process."""
    check_job_env(job_env)
    env = {name: os.environ[name] for name in INHERITED_ENV if name in os.environ}
    env |= {name: os.environ[name] for name in THREAD_COUNT_ENV if name in os.environ}
    env |= {"PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "IDLEGRID_JOB": "1"}
    if max_job_cores:
        env |= dict.fromkeys(THREAD_COUNT_ENV, str(max_job_cores))
    return env | job_env


def popen_kwargs() -> dict:
    """Puts the job in its own group, so Ctrl+C in the agent's window doesn't reach it."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
    return {"start_new_session": True}


def command_prefix(low_priority: bool) -> list[str]:
    """On macOS, `taskpolicy -b` also throttles the job's disk use."""
    if low_priority and sys.platform == "darwin" and shutil.which("taskpolicy"):
        return ["taskpolicy", "-b"]
    return []


def limit_process(process: psutil.Process, low_priority: bool, max_job_cores: int | None) -> None:
    """Lowest priority and an optional core limit. Processes the job starts inherit both."""
    if low_priority:
        process.nice(psutil.IDLE_PRIORITY_CLASS if sys.platform == "win32" else 19)
        if sys.platform.startswith("linux"):
            process.ionice(psutil.IOPRIO_CLASS_IDLE)
    if max_job_cores and hasattr(process, "cpu_affinity"):  # not available on macOS
        process.cpu_affinity(process.cpu_affinity()[:max_job_cores])
