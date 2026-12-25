"""Ready-made objects for tests. Change only what a test is about."""

from idlegrid.common import models


def heartbeat(node_id="node-1", **changes) -> models.Heartbeat:
    """An idle, plugged-in laptop. Nested values are changed with e.g. power={"on_ac_power": False}."""
    data = {
        "node_id": node_id,
        "hostname": f"host-{node_id}",
        "sent_at": 1.0,
        "host_state": "IDLE",
        "metrics": {
            "cpu_percent": 5,
            "host_cpu_percent": 5,
            "cpu_count": 8,
            "ram_percent": 40,
            "ram_available_mb": 8000,
            "ram_total_mb": 16000,
            "disk_free_gb": 100,
            "user_inactivity_sec": 300,
        },
        "power": {"on_ac_power": True, "battery_percent": 90},
        "capabilities": {
            "os": "Windows",
            "os_release": "11",
            "arch": "AMD64",
            "python_version": "3.12",
            "agent_version": "0.1.0",
            "cpu_count": 8,
            "ram_total_mb": 16000,
            "perf_score": 1.0,
            "input_method": "win32_getlastinputinfo",
            "input_precision": "PRECISE",
            "can_prevent_sleep": True,
            "worker_env_hash": "abc",
        },
        "sharing": {},
    }
    for name, value in changes.items():
        data[name] = data[name] | value if isinstance(value, dict) else value
    return models.Heartbeat.model_validate(data)


def prediction(node_id="node-1", q20=1800.0, made_at=0.0, method="model") -> models.IdlePrediction:
    return models.IdlePrediction(
        node_id=node_id,
        made_at=made_at,
        elapsed_idle_sec=300,
        q10_sec=q20 / 2,
        q20_sec=q20,
        q50_sec=q20 * 2,
        method=method,
        model_version="m1",
    )
