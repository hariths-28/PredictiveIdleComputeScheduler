"""What this laptop is and can do. Measured once, when the agent starts."""

from __future__ import annotations

import hashlib
import platform
import re
from importlib import metadata
from pathlib import Path

import psutil

from idlegrid import __version__
from idlegrid.agent.config import AgentConfig
from idlegrid.agent.idle import IdleDetector
from idlegrid.common.models import NodeCapabilities
from idlegrid.common.paths import REPO_ROOT

WORKER_ENV_FILE = REPO_ROOT / "requirements" / "worker-env.txt"


def hash_requirements(lines: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()[:16]


def worker_env_hash(requirements: Path = WORKER_ENV_FILE) -> str:
    """Identifies the installed versions of the shared packages: equal hashes mean equal versions."""
    if not requirements.exists():
        return "unknown"
    installed = []
    for line in requirements.read_text(encoding="utf-8").splitlines():
        name = re.split(r"[=<>~!\[;\s]", line.split("#")[0].strip().lower())[0]
        if not name:
            continue
        try:
            installed.append(f"{name}=={metadata.version(name)}")
        except metadata.PackageNotFoundError:
            installed.append(f"{name}==missing")
    return hash_requirements(installed)


def read_capabilities(
    cfg: AgentConfig, detector: IdleDetector, perf_score: float, can_prevent_sleep: bool
) -> NodeCapabilities:
    return NodeCapabilities(
        os=platform.system(),
        os_release=platform.release(),
        arch=platform.machine(),
        python_version=platform.python_version(),
        agent_version=__version__,
        cpu_count=psutil.cpu_count(logical=True) or 1,
        ram_total_mb=round(psutil.virtual_memory().total / 1024**2, 1),
        perf_score=perf_score,
        input_method=detector.method,
        input_precision=detector.precision,
        can_prevent_sleep=can_prevent_sleep,
        worker_env_hash=worker_env_hash(),
        max_job_cores=cfg.max_job_cores or None,
    )
