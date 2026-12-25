"""Dispatcher settings (PRD Appendix E.1), read from dispatcher.toml with a few environment overrides."""

from __future__ import annotations

import logging
import os
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from idlegrid.dispatcher.policies import POLICIES

logger = logging.getLogger("idlegrid.dispatcher.config")


class ServerConfig(BaseModel):
    bind_host: str = "0.0.0.0"
    port: int = 8000
    data_dir: Path = Path("./data")
    max_bundle_mb: int = 200
    max_result_mb: int = 500
    max_timeout_sec: int = 21600


class SchedulerConfig(BaseModel):
    tick_sec: float = 2.0
    policy: str = "reactive_longest_idle"
    heartbeat_interval_sec: float = 5.0
    offline_after_sec: float = 15.0
    lost_grace_sec: float = 60.0
    start_timeout_sec: float = 60.0
    migrate_after_sec: float = 300.0
    resume_after_idle_sec: float = 120.0
    command_redeliver_after_sec: float = 15.0
    safe_window_sec: float = 1200.0
    expected_worker_env_hash: str = ""
    requeue_boost_lost: int = 5
    requeue_boost_migrated: int = 10

    @field_validator("policy")
    @classmethod
    def _known_policy(cls, name: str) -> str:
        if name not in POLICIES:
            raise ValueError(f"unknown policy {name!r}; choose one of {', '.join(sorted(POLICIES))}")
        return name


class PredictiveConfig(BaseModel):
    quantile: Literal["q10", "q20", "q50"] = "q20"
    safety_factor: float = 1.1
    safety_buffer_sec: float = 60.0
    starvation_after_sec: float = 900.0
    prefer_precise: bool = True


class PolicyConfig(BaseModel):
    predictive: PredictiveConfig = Field(default_factory=PredictiveConfig)


class OracleConfig(BaseModel):
    enabled: bool = True
    model_dir: Path = Path("./data/models")
    refresh_sec: float = 30.0
    history_days: int = 7


class DevConfig(BaseModel):
    sim_nodes: int = 0
    sim_pattern: Literal["manual", "random"] = "manual"


class DispatcherConfig(BaseModel):
    server: ServerConfig = Field(default_factory=ServerConfig)
    scheduler: SchedulerConfig = Field(default_factory=SchedulerConfig)
    policy: PolicyConfig = Field(default_factory=PolicyConfig)
    oracle: OracleConfig = Field(default_factory=OracleConfig)
    dev: DevConfig = Field(default_factory=DevConfig)

    def policy_options(self, name: str) -> dict:
        """Constructor options for a policy: the safety margins apply to all, the rest to `predictive`."""
        options = self.policy.predictive.model_dump()
        if name != "predictive":
            del options["quantile"], options["starvation_after_sec"]
        return options


def load_config(path: Path | None = None) -> DispatcherConfig:
    """Defaults, then the file, then the environment. A missing default file is fine."""
    file = path or Path("dispatcher.toml")
    data: dict = {}
    if path is not None or file.exists():
        data = tomllib.loads(file.read_text(encoding="utf-8"))
        logger.info("Settings read from %s", file)
    server = data.setdefault("server", {})
    for variable, key in (
        ("IDLEGRID_BIND", "bind_host"),
        ("IDLEGRID_PORT", "port"),
        ("IDLEGRID_DATA_DIR", "data_dir"),
    ):
        if value := os.environ.get(variable):
            server[key] = value
    return DispatcherConfig.model_validate(data)
