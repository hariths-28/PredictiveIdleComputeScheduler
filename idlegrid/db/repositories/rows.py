"""Typed rows returned by the repositories, so callers never handle raw tuples."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from pydantic import BaseModel, model_validator

from idlegrid.common.models import (
    AttemptStatus,
    CommandType,
    HostState,
    InputDetection,
    JobKind,
    JobManifest,
    JobStatus,
    NodeStatus,
    StudySpec,
    StudyStatus,
)
from idlegrid.common.timeutil import from_db

JSON_COLUMNS = {"args", "manifest", "metrics", "payload", "spec", "best_params", "config", "summary"}


class DbRow(BaseModel):
    """Turns what MySQL returns (datetimes, JSON text, 0/1) into plain Python values."""

    @model_validator(mode="before")
    @classmethod
    def _from_mysql(cls, data: Any) -> Any:
        row = dict(data)
        for column, value in row.items():
            if isinstance(value, datetime):
                row[column] = from_db(value)
            elif column in JSON_COLUMNS and isinstance(value, str | bytes):
                row[column] = json.loads(value)
        return row


class UserRow(DbRow):
    user_id: str
    display_name: str
    is_admin: bool
    created_at: float


class NodeRow(DbRow):
    node_id: str
    owner_user_id: str
    hostname: str
    os: str
    os_release: str | None
    arch: str | None
    python_version: str | None
    agent_version: str | None
    cpu_count: int | None
    ram_total_mb: float | None
    perf_score: float | None
    input_method: str | None
    input_precision: InputDetection | None
    can_prevent_sleep: bool | None
    worker_env_hash: str | None
    accepting_jobs: bool
    require_ac_power: bool
    dedicated_mode: bool
    status: NodeStatus
    host_state: HostState | None
    cpu_percent: float | None
    host_cpu_percent: float | None
    ram_percent: float | None
    ram_available_mb: float | None
    user_inactivity_sec: float | None
    on_ac_power: bool | None
    battery_percent: float | None
    current_attempt_id: str | None
    available_since: float | None
    predicted_q10_sec: float | None
    predicted_q20_sec: float | None
    predicted_q50_sec: float | None
    prediction_method: str | None
    prediction_model: str | None
    prediction_at: float | None
    last_ip: str | None
    last_heartbeat_at: float
    first_seen_at: float


class JobRow(DbRow):
    job_id: str
    user_id: str
    job_name: str
    kind: JobKind
    status: JobStatus
    priority: int
    entrypoint: str
    args: list[str] | None
    manifest: JobManifest
    bundle_path: str
    bundle_sha256: str
    bundle_size: int
    estimated_runtime_sec: int
    timeout_seconds: int
    ram_required_mb: int
    study_id: str | None
    trial_number: int | None
    experiment_run_id: str | None
    current_attempt_id: str | None
    final_attempt_id: str | None
    attempts_count: int
    created_at: float
    queued_at: float
    started_at: float | None
    completed_at: float | None
    exit_code: int | None
    error_message: str | None
    objective_value: float | None


class AttemptRow(DbRow):
    attempt_id: str
    job_id: str
    attempt_no: int
    node_id: str
    status: AttemptStatus
    policy_name: str
    experiment_run_id: str | None
    assigned_at: float
    started_at: float | None
    ended_at: float | None
    end_reason: str | None
    paused_since: float | None
    active_seconds: float
    pause_count: int
    total_pause_sec: float
    predicted_q20_sec: float | None
    predicted_q50_sec: float | None
    required_sec: float | None
    exit_code: int | None
    peak_cpu_percent: float | None
    peak_ram_mb: float | None
    log_bytes: int
    result_path: str | None
    result_sha256: str | None
    metrics: dict[str, Any] | None


class CommandRow(DbRow):
    command_id: str
    node_id: str
    attempt_id: str | None
    type: CommandType
    payload: dict[str, Any]
    created_at: float
    delivered_at: float | None
    delivery_count: int
    acked_at: float | None
    ok: bool | None
    error: str | None


class StudyRow(DbRow):
    study_id: str
    optuna_study_name: str
    user_id: str
    name: str
    direction: str
    spec: StudySpec
    status: StudyStatus
    n_trials: int
    max_parallel: int
    asked: int
    completed: int
    failed: int
    best_value: float | None
    best_params: dict[str, Any] | None
    best_trial_number: int | None
    objective_bundle_path: str
    objective_bundle_sha256: str
    priority: int
    experiment_run_id: str | None
    created_at: float
    finished_at: float | None


class ExperimentRow(DbRow):
    run_id: str
    name: str
    policy: str
    notes: str | None
    config: dict[str, Any] | None
    is_active: bool
    started_at: float
    finished_at: float | None
    summary: dict[str, Any] | None


class ModelRow(DbRow):
    model_id: str
    path: str
    variant: str
    trained_at: float
    train_from: float
    train_to: float
    metrics: dict[str, Any]
    is_active: bool
    notes: str | None
