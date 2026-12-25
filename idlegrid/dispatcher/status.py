"""What state is a laptop in? One pure function (PRD Appendix F.1)."""

from __future__ import annotations

from idlegrid.common.models import Heartbeat, HostState, IdlePrediction, NodeStatus


def compute_node_status(
    hb: Heartbeat,
    *,
    last_heartbeat_at: float,
    now: float,
    has_attempt: bool,
    accepting_jobs: bool,
    prediction: IdlePrediction | None,
    offline_after_sec: float,
    safe_window_sec: float,
    expected_worker_env_hash: str = "",
) -> NodeStatus:
    """The first rule that matches wins.

    `accepting_jobs` is the drain switch on the server; `hb.sharing` is the owner's switch on the laptop.
    """
    if now - last_heartbeat_at > offline_after_sec:
        return NodeStatus.OFFLINE
    if not (accepting_jobs and hb.sharing.accepting_jobs):
        return NodeStatus.DRAINING
    if expected_worker_env_hash and hb.capabilities.worker_env_hash != expected_worker_env_hash:
        return NodeStatus.UNSCHEDULABLE
    if has_attempt:
        return NodeStatus.RUNNING_JOB
    if hb.host_state == HostState.ACTIVE:
        return NodeStatus.HOST_ACTIVE
    if hb.host_state == HostState.BUSY:
        return NodeStatus.HOST_BUSY
    if hb.host_state == HostState.UNKNOWN:
        return NodeStatus.UNSCHEDULABLE
    if hb.sharing.require_ac_power and hb.power.on_ac_power is False:
        return NodeStatus.UNSCHEDULABLE
    if prediction is not None and prediction.method != "none" and prediction.q20_sec >= safe_window_sec:
        return NodeStatus.IDLE_SAFE
    return NodeStatus.IDLE_RISKY
