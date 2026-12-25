"""The rules that protect the owner, with a pretend worker so that every case is quick to check."""

import csv
import time
from types import SimpleNamespace

import pytest

from idlegrid.agent.config import AgentConfig
from idlegrid.agent.killswitch import KillSwitch
from idlegrid.devtools.fake_agents import FakeIdleDetector


class PretendWorker:
    def __init__(self):
        self.running = True
        self.attempt = SimpleNamespace(attempt_id="j-a1", paused_at=time.time(), manual_pause=False)
        self.aborted = None

    def is_running(self):
        return self.running

    def paused_attempt(self):
        return None if self.running or self.aborted else self.attempt

    def pause(self):
        self.running = False
        return True

    def resume(self):
        self.running = True

    def abort(self, attempt_id, reason):
        self.aborted = (attempt_id, reason)


class Setup:
    def __init__(self, tmp_path, **changes):
        self.cfg = AgentConfig(data_dir=tmp_path, **changes)
        self.detector = FakeIdleDetector()
        self.worker = PretendWorker()
        self.sample = SimpleNamespace(host_state="IDLE", on_ac_power=True)
        self.silent_sec = 0.0
        self.switch = KillSwitch(
            self.cfg, self.detector, self.worker, lambda: self.sample, lambda: self.silent_sec
        )

    def step(self):
        self.switch.step()
        return self.worker.running


def test_owner_input_pauses_and_is_measured(tmp_path):
    s = Setup(tmp_path)
    assert s.step()
    s.detector.set_active(True)
    assert not s.step()
    rows = list(csv.DictReader(open(s.switch.latency_file, encoding="utf-8")))
    assert len(rows) == 1 and float(rows[0]["latency_sec"]) < 0.5
    assert rows[0]["method"] == "simulated"


def test_resumes_only_after_the_owner_has_been_away_long_enough(tmp_path):
    s = Setup(tmp_path, resume_after_idle_sec=120)
    s.worker.running = False
    s.detector.set_active(False, idle_for_sec=100)
    assert not s.step()
    s.detector.set_active(False, idle_for_sec=121)
    assert s.step()


def test_a_job_paused_by_hand_stays_paused(tmp_path):
    s = Setup(tmp_path)
    s.worker.running, s.worker.attempt.manual_pause = False, True
    assert not s.step()


@pytest.mark.parametrize(
    ("sample", "changes", "runs"),
    [
        ({"on_ac_power": False}, {}, False),
        ({"on_ac_power": None}, {}, True),  # a desktop has no battery
        ({"on_ac_power": False}, {"require_ac_power": False}, True),
        ({"host_state": "BUSY"}, {}, False),
        ({"host_state": "BUSY"}, {"pause_on_host_busy": False}, True),
        ({"host_state": "UNKNOWN"}, {}, False),
        ({}, {"accepting_jobs": False}, False),
    ],
)
def test_other_reasons_to_pause(tmp_path, sample, changes, runs):
    s = Setup(tmp_path, **changes)
    vars(s.sample).update(sample)
    assert s.step() is runs
    assert not s.switch.latency_file.exists()  # only the owner's input counts as pause latency


def test_unreadable_input_does_not_pause_until_the_sample_agrees(tmp_path):
    s = Setup(tmp_path)
    s.detector.seconds_since_input = lambda: None
    assert s.step()
    s.worker.running = False
    assert not s.step()  # but it never resumes a job blindly


def test_dedicated_machine_ignores_input(tmp_path):
    s = Setup(tmp_path, dedicated_mode=True)
    s.detector.set_active(True)
    assert s.step()
    s.worker.running = False
    assert s.step()


def test_long_offline_pause_ends_the_attempt(tmp_path):
    s = Setup(tmp_path, migrate_after_sec=300)
    s.worker.running = False
    s.detector.set_active(True)
    s.worker.attempt.paused_at = time.time() - 361
    s.step()
    assert s.worker.aborted is None  # still in contact, so the dispatcher decides
    s.silent_sec = 361
    s.step()
    assert s.worker.aborted == ("j-a1", "aborted_offline")
