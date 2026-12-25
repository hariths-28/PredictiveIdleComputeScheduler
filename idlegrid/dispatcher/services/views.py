"""Builds what the API returns (NodeView, JobView, ...) from database rows."""

from __future__ import annotations

import time

from sqlalchemy import Connection

from idlegrid.common.models import (
    AttemptStatus,
    AttemptView,
    ExperimentRunView,
    IdlePrediction,
    JobView,
    NodeMetrics,
    NodeView,
    PowerInfo,
)
from idlegrid.db.repositories import attempts, nodes, users
from idlegrid.db.repositories.rows import AttemptRow, ExperimentRow, JobRow, NodeRow

WASTED = {AttemptStatus.MIGRATED, AttemptStatus.LOST}


def _prediction(node: NodeRow, now: float) -> IdlePrediction | None:
    """The stored prediction, unless it is about an earlier idle period."""
    if node.prediction_at is None or node.available_since is None:
        return None
    if node.prediction_at < node.available_since:
        return None
    return IdlePrediction(
        node_id=node.node_id,
        made_at=node.prediction_at,
        elapsed_idle_sec=max(0.0, now - node.available_since),
        q10_sec=node.predicted_q10_sec,
        q20_sec=node.predicted_q20_sec,
        q50_sec=node.predicted_q50_sec,
        method=node.prediction_method,
        model_version=node.prediction_model,
    )


def node_views(
    conn: Connection, rows: list[NodeRow], latest_metrics: dict[str, NodeMetrics]
) -> list[NodeView]:
    owner_names = users.names(conn)
    now = time.time()
    views = []
    for node in rows:
        attempt = attempts.get(conn, node.current_attempt_id) if node.current_attempt_id else None
        views.append(
            NodeView(
                node_id=node.node_id,
                owner_user_id=node.owner_user_id,
                owner_name=owner_names.get(node.owner_user_id, "?"),
                hostname=node.hostname,
                os=node.os,
                os_release=node.os_release,
                arch=node.arch,
                status=node.status,
                host_state=node.host_state,
                metrics=latest_metrics.get(node.node_id),
                power=PowerInfo(on_ac_power=node.on_ac_power, battery_percent=node.battery_percent),
                perf_score=node.perf_score,
                input_method=node.input_method,
                input_precision=node.input_precision,
                accepting_jobs=node.accepting_jobs,
                current_job_id=attempt.job_id if attempt else None,
                current_attempt_id=node.current_attempt_id,
                current_attempt_status=attempt.status if attempt else None,
                prediction=_prediction(node, now),
                available_since=node.available_since,
                last_heartbeat_at=node.last_heartbeat_at,
                first_seen_at=node.first_seen_at,
            )
        )
    return views


def paused_so_far(attempt: AttemptRow) -> float:
    current = time.time() - attempt.paused_since if attempt.paused_since else 0.0
    return attempt.total_pause_sec + max(0.0, current)


def attempt_view(attempt: AttemptRow, hostname: str | None) -> AttemptView:
    return AttemptView(
        **attempt.model_dump(
            include=AttemptView.model_fields.keys() - {"hostname", "total_pause_duration_sec"}
        ),
        hostname=hostname,
        total_pause_duration_sec=paused_so_far(attempt),
    )


def job_views(conn: Connection, rows: list[JobRow], *, with_attempts: bool = False) -> list[JobView]:
    by_job: dict[str, list[AttemptRow]] = {}
    for attempt in attempts.list_for_jobs(conn, [job.job_id for job in rows]):
        by_job.setdefault(attempt.job_id, []).append(attempt)
    hostnames = {node.node_id: node.hostname for node in nodes.list_all(conn)}
    return [_job_view(job, by_job.get(job.job_id, []), hostnames, with_attempts) for job in rows]


def _job_view(
    job: JobRow, tries: list[AttemptRow], hostnames: dict[str, str], with_attempts: bool
) -> JobView:
    shown_id = job.current_attempt_id or job.final_attempt_id
    shown = next((a for a in tries if a.attempt_id == shown_id), None)
    view = JobView(
        **job.model_dump(include=JobView.model_fields.keys() - {"args"}),
        args=job.args or [],
        duration_seconds=(job.completed_at or time.time()) - job.created_at,
        wasted_seconds=sum(a.active_seconds for a in tries if a.status in WASTED),
        pause_count=sum(a.pause_count for a in tries),
        total_pause_duration_sec=sum(paused_so_far(a) for a in tries),
    )
    if shown:
        view.assigned_node_id = shown.node_id
        view.assigned_hostname = hostnames.get(shown.node_id)
        view.active_seconds = shown.active_seconds
        view.peak_cpu_percent = shown.peak_cpu_percent or 0.0
        view.peak_ram_mb = shown.peak_ram_mb or 0.0
        view.artifact_files = (shown.metrics or {}).get("artifact_files", [])
    if with_attempts:
        view.attempts = [attempt_view(a, hostnames.get(a.node_id)) for a in tries]
    return view


def experiment_view(run: ExperimentRow) -> ExperimentRunView:
    return ExperimentRunView(**run.model_dump() | {"notes": run.notes or "", "config": run.config or {}})
