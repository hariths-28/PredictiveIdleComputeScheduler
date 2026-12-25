"""PRD Appendix F.1: the node status truth table."""

import pytest
from factories import heartbeat, prediction

from idlegrid.dispatcher.status import compute_node_status


def status(hb=None, **changes):
    known = dict(
        last_heartbeat_at=100,
        now=105,
        has_attempt=False,
        accepting_jobs=True,
        prediction=None,
        offline_after_sec=15,
        safe_window_sec=1200,
    )
    return compute_node_status(hb or heartbeat(), **known | changes).value


@pytest.mark.parametrize(
    ("hb", "changes", "expected"),
    [
        ({}, {}, "IDLE_RISKY"),
        ({}, {"prediction": prediction(q20=1200)}, "IDLE_SAFE"),
        ({}, {"prediction": prediction(q20=1199)}, "IDLE_RISKY"),
        ({}, {"prediction": prediction(q20=9999, method="none")}, "IDLE_RISKY"),
        ({"host_state": "ACTIVE"}, {}, "HOST_ACTIVE"),
        ({"host_state": "BUSY"}, {}, "HOST_BUSY"),
        ({"host_state": "UNKNOWN"}, {}, "UNSCHEDULABLE"),
        ({"power": {"on_ac_power": False}}, {}, "UNSCHEDULABLE"),
        ({"power": {"on_ac_power": None}}, {}, "IDLE_RISKY"),
        ({"power": {"on_ac_power": False}, "sharing": {"require_ac_power": False}}, {}, "IDLE_RISKY"),
        ({"host_state": "ACTIVE"}, {"has_attempt": True}, "RUNNING_JOB"),
        ({"sharing": {"accepting_jobs": False}}, {"has_attempt": True}, "DRAINING"),
        ({}, {"accepting_jobs": False}, "DRAINING"),
        ({}, {"now": 116}, "OFFLINE"),
        ({"sharing": {"accepting_jobs": False}}, {"now": 116}, "OFFLINE"),
        ({}, {"expected_worker_env_hash": "other"}, "UNSCHEDULABLE"),
        ({}, {"expected_worker_env_hash": "abc"}, "IDLE_RISKY"),
    ],
)
def test_truth_table(hb, changes, expected):
    assert status(heartbeat(**hb), **changes) == expected
