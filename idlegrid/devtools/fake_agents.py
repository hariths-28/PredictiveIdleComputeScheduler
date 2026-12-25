"""Simulated laptops: the real agent, with a pretend owner (PRD 10.3.13).

Each one runs the same NodeAgent as a real laptop, talks to the dispatcher over HTTP and really runs
its jobs. Only the keyboard and mouse are fake. That makes the whole system testable on one computer.
"""

from __future__ import annotations

import os
import random
import threading
import time
from pathlib import Path

from sqlalchemy import Engine

from idlegrid.agent.agent import NodeAgent
from idlegrid.agent.config import AgentConfig
from idlegrid.db.repositories import users
from idlegrid.dispatcher.config import DispatcherConfig

SIM_USER = "Simulated laptops"
SIM_PREFIX = "node-sim-"
ALREADY_IDLE_SEC = 600.0
# Speed scores, so that the laptops differ as real ones do.
SPEEDS = (1.0, 1.6, 0.7, 1.2)


class FakeIdleDetector:
    """An owner who is either typing right now or has been away for a while."""

    method = "simulated"
    precision = "PRECISE"

    def __init__(self, idle_for_sec: float = ALREADY_IDLE_SEC):
        self.set_active(False, idle_for_sec)

    def set_active(self, active: bool, idle_for_sec: float = ALREADY_IDLE_SEC) -> None:
        self._active = active
        self._last_input = time.monotonic() - (0.0 if active else idle_for_sec)

    def seconds_since_input(self) -> float | None:
        return 0.0 if self._active else round(time.monotonic() - self._last_input, 2)


def simulated_config(url: str, token: str, node_id: str, data_dir: Path, **changes) -> AgentConfig:
    """All simulated laptops share one computer, so its real load and battery must not stop them."""
    settings = {
        "dispatcher_url": url,
        "token": token,
        "node_id": node_id,
        "data_dir": data_dir,
        "host_busy_cpu_percent": 101,
        "host_busy_ram_percent": 101,
        "require_ac_power": False,
    }
    return AgentConfig(**settings | changes)


class FakeFleet:
    def __init__(self, url: str, token: str, count: int, data_dir: Path, **config_changes):
        self.detectors: dict[str, FakeIdleDetector] = {}
        self.agents: dict[str, NodeAgent] = {}
        self._stopping = threading.Event()
        for number in range(1, count + 1):
            node_id = f"{SIM_PREFIX}{number}"
            detector = self.detectors[node_id] = FakeIdleDetector()
            cfg = simulated_config(url, token, node_id, data_dir / node_id, **config_changes)
            speed = SPEEDS[(number - 1) % len(SPEEDS)]
            hostname = f"Simulated laptop {number}"
            self.agents[node_id] = NodeAgent(cfg, detector, perf_score=speed, hostname=hostname)

    def start(self, pattern: str = "manual") -> None:
        for agent in self.agents.values():
            agent.start()
        if pattern == "random":
            for number, detector in enumerate(self.detectors.values()):
                threading.Thread(target=self._random_owner, args=(detector, number), daemon=True).start()

    def _random_owner(self, detector: FakeIdleDetector, seed: int) -> None:
        """Works for about a minute, then leaves for about five."""
        rng = random.Random(seed)
        while True:
            for active, typical_sec in ((False, 300), (True, 60)):
                detector.set_active(active)
                if self._stopping.wait(typical_sec * rng.lognormvariate(0, 0.6)):
                    return

    def set_owner_active(self, node_id: str, active: bool) -> bool:
        """Returns False if there is no such simulated laptop."""
        if node_id not in self.detectors:
            return False
        self.detectors[node_id].set_active(active)
        return True

    def stop(self) -> None:
        self._stopping.set()
        for agent in self.agents.values():
            agent.stop()


def simulation_token(engine: Engine) -> str:
    """A fresh token for the user who owns all simulated laptops."""
    with engine.begin() as conn:
        for user in users.list_users(conn):
            if user.display_name == SIM_USER:
                return users.rotate_token(conn, user.user_id)
        return users.create_user(conn, SIM_USER)[1]


def start_fleet(engine: Engine, cfg: DispatcherConfig) -> FakeFleet:
    # These laptops share one processor. If every job used all its cores, they would slow each other down.
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    fleet = FakeFleet(
        url=f"http://127.0.0.1:{cfg.server.port}",
        token=simulation_token(engine),
        count=cfg.dev.sim_nodes,
        data_dir=cfg.server.data_dir.resolve() / "sim",
    )
    fleet.start(cfg.dev.sim_pattern)
    return fleet
