"""Admin controls, experiments and simulated-laptop controls (PRD Appendix B.3 and B.4)."""

from __future__ import annotations

import time

from fastapi import APIRouter
from pydantic import BaseModel, Field

from idlegrid.common.models import ExperimentRunView, NodeView
from idlegrid.db.analytics import experiment_summary
from idlegrid.db.repositories import experiments
from idlegrid.dispatcher.api.nodes import get_node
from idlegrid.dispatcher.deps import AdminUser, CurrentUser, Grid, GridDep
from idlegrid.dispatcher.errors import ApiError, not_found
from idlegrid.dispatcher.services.views import experiment_view

router = APIRouter(prefix="/api/v1", tags=["admin"])


class PolicyChange(BaseModel):
    policy: str


class RuntimeChange(BaseModel):
    """Shorter waits make a live demo watchable."""

    migrate_after_sec: float | None = Field(default=None, ge=5)
    resume_after_idle_sec: float | None = Field(default=None, ge=3)


class ExperimentStart(BaseModel):
    name: str
    policy: str
    notes: str = ""
    config: dict = Field(default_factory=dict)


class SimulatedActivity(BaseModel):
    active: bool


def _set_policy(grid: Grid, name: str) -> None:
    try:
        grid.scheduler.set_policy(name)
    except ValueError as e:
        raise ApiError(400, "unknown_policy", str(e)) from e


@router.get("/admin/config")
def show_config(grid: GridDep, _: AdminUser) -> dict:
    """The settings in use. Database URLs are never part of them."""
    return grid.cfg.model_dump(mode="json") | {"sim_nodes": grid.cfg.dev.sim_nodes}


@router.post("/admin/policy")
def change_policy(change: PolicyChange, grid: GridDep, _: AdminUser) -> dict[str, str]:
    _set_policy(grid, change.policy)
    return {"policy": change.policy}


@router.post("/admin/runtime")
def change_runtime(change: RuntimeChange, grid: GridDep, _: AdminUser) -> dict[str, float]:
    settings = grid.cfg.scheduler
    for name, value in change.model_dump(exclude_none=True).items():
        setattr(settings, name, value)
    return {
        "migrate_after_sec": settings.migrate_after_sec,
        "resume_after_idle_sec": settings.resume_after_idle_sec,
    }


@router.post("/admin/oracle/reload")
def reload_oracle(grid: GridDep, _: AdminUser) -> dict[str, str | None]:
    return {"model_version": grid.oracle.reload()}


@router.post("/experiments", status_code=201)
def start_experiment(start: ExperimentStart, grid: GridDep, _: AdminUser) -> ExperimentRunView:
    """Jobs submitted from now on belong to this run, until it is finished."""
    _set_policy(grid, start.policy)
    with grid.engine.begin() as conn:
        run_id = experiments.create(conn, start.name, start.policy, start.notes, start.config, time.time())
        return experiment_view(experiments.get(conn, run_id))


@router.post("/experiments/{run_id}/finish")
def finish_experiment(run_id: str, grid: GridDep, _: AdminUser) -> ExperimentRunView:
    with grid.engine.begin() as conn:
        if experiments.get(conn, run_id) is None:
            raise not_found("Experiment run")
        now = time.time()
        summary = experiment_summary(conn, run_id, now)
        experiments.finish(conn, run_id, summary.model_dump(mode="json"), now)
        return experiment_view(experiments.get(conn, run_id))


@router.get("/experiments")
def list_experiments(grid: GridDep, _: AdminUser) -> list[ExperimentRunView]:
    with grid.engine.connect() as conn:
        return [experiment_view(run) for run in experiments.list_all(conn)]


@router.get("/experiments/{run_id}")
def get_experiment(run_id: str, grid: GridDep, _: AdminUser) -> ExperimentRunView:
    """For a run that is still going, the summary is computed as of now."""
    with grid.engine.connect() as conn:
        run = experiments.get(conn, run_id)
        if run is None:
            raise not_found("Experiment run")
        view = experiment_view(run)
        if view.summary is None:
            view.summary = experiment_summary(conn, run_id, time.time())
        return view


@router.post("/dev/nodes/{node_id}/simulate-activity")
def simulate_activity(
    node_id: str, activity: SimulatedActivity, grid: GridDep, user: CurrentUser
) -> NodeView:
    """Pretend the owner of a simulated laptop came back or left."""
    if grid.fleet is None or not grid.fleet.set_owner_active(node_id, activity.active):
        raise not_found("Simulated laptop")
    return get_node(node_id, grid, user)
