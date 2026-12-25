import subprocess
import sys
import time

import pytest

from idlegrid.agent.config import AgentConfig
from idlegrid.agent.metrics import MetricsCollector, decide_host_state
from idlegrid.devtools.fake_agents import FakeIdleDetector


@pytest.mark.parametrize(
    ("precision", "inactivity", "cpu", "ram", "state"),
    [
        ("PRECISE", 300, 5, 50, "IDLE"),
        ("PRECISE", 119, 5, 50, "ACTIVE"),
        ("PRECISE", 120, 5, 50, "IDLE"),
        ("PRECISE", 0, 90, 99, "ACTIVE"),
        ("PRECISE", 300, 41, 50, "BUSY"),
        ("PRECISE", 300, 5, 93, "BUSY"),
        ("PRECISE", None, 5, 50, "UNKNOWN"),
        ("NONE", 300, 5, 50, "UNKNOWN"),
    ],
)
def test_host_state(tmp_path, precision, inactivity, cpu, ram, state):
    assert decide_host_state(AgentConfig(data_dir=tmp_path), precision, inactivity, cpu, ram) == state


def test_dedicated_machine_ignores_input(tmp_path):
    cfg = AgentConfig(data_dir=tmp_path, dedicated_mode=True)
    assert decide_host_state(cfg, "NONE", None, 5, 50) == "IDLE"
    assert decide_host_state(cfg, "PRECISE", 0, 90, 50) == "BUSY"


def test_our_own_job_does_not_count_as_the_owner_being_busy(tmp_path):
    collector = MetricsCollector(AgentConfig(data_dir=tmp_path), FakeIdleDetector())
    burner = subprocess.Popen([sys.executable, "-c", "while True: pass"])
    try:
        collector.collect([burner.pid])
        time.sleep(1.0)
        assert collector._job_cpu_percent([burner.pid]) > 30  # one busy core, on a possibly loaded machine
        sample = collector.collect([burner.pid])
        assert 0 <= sample.host_cpu_percent <= sample.cpu_percent
    finally:
        burner.kill()
        burner.wait()


def test_a_real_sample_has_sensible_values(tmp_path):
    sample = MetricsCollector(AgentConfig(data_dir=tmp_path), FakeIdleDetector(400)).collect()
    assert sample.cpu_count >= 1
    assert 0 < sample.ram_available_mb < sample.ram_total_mb
    assert sample.user_inactivity_sec == pytest.approx(400, abs=2)
