"""Agent settings (PRD Appendix E.2), read from ~/.idlegrid/agent.toml.

Only the standard library is used here, so the usage logger can run with nothing but psutil installed.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import tomllib
import uuid
from dataclasses import dataclass, field, fields
from pathlib import Path

logger = logging.getLogger("idlegrid.agent.config")

DEFAULT_DATA_DIR = Path.home() / ".idlegrid"


@dataclass
class AgentConfig:
    dispatcher_url: str = "http://127.0.0.1:8000"
    token: str = field(default="", repr=False)
    node_id: str = ""  # filled in from ~/.idlegrid/node_id
    heartbeat_interval_sec: float = 5.0
    usage_interval_sec: float = 15.0
    usage_upload_interval_sec: float = 60.0
    idle_threshold_sec: float = 120.0  # must equal idlegrid.oracle.availability.IDLE_THRESHOLD_SEC
    pause_if_inactivity_below_sec: float = 2.0
    resume_after_idle_sec: float = 120.0  # the dispatcher may override this one
    migrate_after_sec: float = 300.0  # and this one
    killswitch_poll_sec: float = 0.25
    host_busy_cpu_percent: float = 40.0
    host_busy_ram_percent: float = 92.0
    pause_on_host_busy: bool = True
    require_ac_power: bool = True
    accepting_jobs: bool = True
    dedicated_mode: bool = False  # for a machine without an owner: input is ignored
    max_job_cores: int = 0  # 0 = no limit
    data_dir: Path = DEFAULT_DATA_DIR
    keep_workspaces: int = 5
    log_level: str = "INFO"

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir).expanduser()
        self.dispatcher_url = self.dispatcher_url.rstrip("/")
        if not self.node_id:
            self.node_id = load_or_create_node_id(self.data_dir)

    @property
    def usage_dir(self) -> Path:
        return self.data_dir / "usage"

    @property
    def work_dir(self) -> Path:
        return self.data_dir / "work"

    @property
    def outbox_dir(self) -> Path:
        return self.data_dir / "outbox"

    @property
    def metrics_dir(self) -> Path:
        return self.data_dir / "metrics"


def load_or_create_node_id(data_dir: Path) -> str:
    """This laptop's permanent ID. Saved on first use, because the MAC address it is made from can change."""
    path = data_dir / "node_id"
    if path.exists() and (saved := path.read_text(encoding="utf-8").strip()):
        return saved
    unique = f"{socket.gethostname()}-{uuid.getnode()}"
    node_id = f"node-{uuid.uuid5(uuid.NAMESPACE_DNS, unique).hex[:12]}"
    data_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(node_id + "\n", encoding="utf-8")
    return node_id


def config_path(data_dir: Path = DEFAULT_DATA_DIR) -> Path:
    return data_dir / "agent.toml"


def read_settings(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def load_config(path: Path | None = None, **overrides) -> AgentConfig:
    """Defaults, then the file, then the environment, then the given overrides (None = not given)."""
    path = path or config_path()
    settings = read_settings(path)
    known = {f.name for f in fields(AgentConfig)}
    for name in sorted(settings.keys() - known):
        logger.warning("Unknown setting %r in %s is ignored", name, path)
        del settings[name]
    for variable, name in (("IDLEGRID_URL", "dispatcher_url"), ("IDLEGRID_TOKEN", "token")):
        if value := os.environ.get(variable):
            settings[name] = value
    settings |= {name: value for name, value in overrides.items() if value is not None}
    return AgentConfig(**settings)


def save_settings(path: Path, **changes) -> None:
    """Changes some settings in agent.toml. The file may hold the token, so only its owner may read it."""
    settings = read_settings(path) | changes
    lines = [f"{name} = {json.dumps(value)}" for name, value in settings.items()]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600)
    path.chmod(0o600)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
