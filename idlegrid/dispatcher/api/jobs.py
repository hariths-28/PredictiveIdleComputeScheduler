"""Submitting, watching and cancelling jobs (PRD Appendix B.2)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import FileResponse

from idlegrid.common.models import CommandType, JobStatus, JobView, LogChunk
from idlegrid.db.repositories import jobs
from idlegrid.dispatcher.deps import CurrentUser, Grid, GridDep
from idlegrid.dispatcher.errors import ApiError, not_found
from idlegrid.dispatcher.services.views import job_views

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


def _view(grid: Grid, job_id: str) -> JobView:
    with grid.engine.connect() as conn:
        job = jobs.get(conn, job_id)
        if job is None:
            raise not_found("Job")
        return job_views(conn, [job], with_attempts=True)[0]


@router.post("", status_code=201)
def submit_job(
    grid: GridDep,
    user: CurrentUser,
    bundle: Annotated[UploadFile | None, File()] = None,
    preset: Annotated[str | None, Form()] = None,
) -> JobView:
    """Takes a job bundle (.zip), a single .py script, or the name of a built-in demo."""
    if bundle is not None and (bundle.filename or "").endswith(".py"):
        job = grid.job_service.submit_script(bundle.filename, bundle.file.read(), user)
    elif bundle is not None:
        job = grid.job_service.submit_bundle(bundle.file, user)
    elif preset:
        job = grid.job_service.submit_preset(preset, user)
    else:
        raise ApiError(400, "nothing_submitted", "Send a job bundle or a preset name")
    return _view(grid, job.job_id)


@router.get("")
def list_jobs(
    grid: GridDep,
    _: CurrentUser,
    status: Annotated[list[JobStatus] | None, Query()] = None,
    user: str | None = None,
    study: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[JobView]:
    with grid.engine.connect() as conn:
        rows = jobs.list_jobs(conn, status=status, user_id=user, study_id=study, limit=limit, offset=offset)
        return job_views(conn, rows)


@router.get("/{job_id}")
def get_job(job_id: str, grid: GridDep, _: CurrentUser) -> JobView:
    return _view(grid, job_id)


@router.get("/{job_id}/logs")
def get_logs(job_id: str, grid: GridDep, _: CurrentUser, offset: Annotated[int, Query(ge=0)] = 0) -> LogChunk:
    return grid.job_service.read_logs(job_id, offset)


@router.get("/{job_id}/result")
def download_result(job_id: str, grid: GridDep, _: CurrentUser) -> FileResponse:
    path = grid.job_service.result_path(job_id)
    return FileResponse(path, media_type="application/zip", filename=f"result_{job_id}.zip")


@router.post("/{job_id}/cancel")
def cancel_job(job_id: str, grid: GridDep, user: CurrentUser) -> JobView:
    grid.job_service.cancel(job_id, user)
    return _view(grid, job_id)


@router.post("/{job_id}/pause")
def pause_job(job_id: str, grid: GridDep, user: CurrentUser) -> dict[str, bool]:
    grid.job_service.send_manual(job_id, user, CommandType.PAUSE)
    return {"queued": True}


@router.post("/{job_id}/resume")
def resume_job(job_id: str, grid: GridDep, user: CurrentUser) -> dict[str, bool]:
    grid.job_service.send_manual(job_id, user, CommandType.RESUME)
    return {"queued": True}
