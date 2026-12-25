"""Endpoints called by the agent on each laptop (PRD Appendix B.1)."""

from __future__ import annotations

import time
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

from idlegrid.common.models import Heartbeat, HeartbeatResponse, JobResult, UsageBatch, UsageBatchResponse
from idlegrid.db.repositories import nodes, usage
from idlegrid.dispatcher.deps import CurrentUser, GridDep
from idlegrid.dispatcher.errors import ApiError, forbidden, not_found

router = APIRouter(prefix="/api/v1", tags=["agent"])

MAX_LOG_CHUNK_BYTES = 1024 * 1024


class LogUpload(BaseModel):
    offset: int = Field(ge=0)
    text: str


@router.post("/heartbeat")
def heartbeat(hb: Heartbeat, request: Request, grid: GridDep, user: CurrentUser) -> HeartbeatResponse:
    client_ip = request.client.host if request.client else ""
    return grid.node_service.handle_heartbeat(hb, user, client_ip, time.time())


@router.post("/usage")
def upload_usage(batch: UsageBatch, grid: GridDep, user: CurrentUser) -> UsageBatchResponse:
    if any(sample.node_id != batch.node_id for sample in batch.samples):
        raise ApiError(400, "mixed_nodes", "Every sample must belong to the batch's node_id")
    with grid.engine.begin() as conn:
        node = nodes.get(conn, batch.node_id)
        if node is None:
            raise not_found("Laptop (it must send a heartbeat first)")
        if node.owner_user_id != user.user_id and not user.is_admin:
            raise forbidden("This laptop is registered to another user")
        accepted, duplicates = usage.insert_batch_ignore(conn, batch.node_id, batch.samples)
    return UsageBatchResponse(accepted=accepted, duplicates=duplicates)


@router.get("/attempts/{attempt_id}/bundle")
def download_bundle(attempt_id: str, grid: GridDep, user: CurrentUser) -> FileResponse:
    path = grid.job_service.bundle_for_attempt(attempt_id, user)
    return FileResponse(path, media_type="application/zip")


@router.post("/attempts/{attempt_id}/logs")
def upload_logs(attempt_id: str, chunk: LogUpload, grid: GridDep, user: CurrentUser) -> dict[str, int]:
    if len(chunk.text.encode("utf-8")) > MAX_LOG_CHUNK_BYTES:
        raise ApiError(413, "too_large", "Send at most 1 MB of log text at a time")
    return {"next_offset": grid.job_service.append_log(attempt_id, chunk.offset, chunk.text, user)}


@router.post("/attempts/{attempt_id}/result")
def upload_result(
    attempt_id: str,
    grid: GridDep,
    user: CurrentUser,
    result_json: Annotated[str, Form()],
    result_bundle: Annotated[UploadFile | None, File()] = None,
) -> dict[str, bool]:
    try:
        result = JobResult.model_validate_json(result_json)
    except ValidationError as e:
        raise ApiError(422, "invalid_result", str(e)) from e
    if result.status.value not in ("COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"):
        raise ApiError(422, "invalid_result", f"{result.status.value} is not a final status")
    grid.job_service.accept_result(attempt_id, result, result_bundle.file if result_bundle else None, user)
    return {"accepted": True}
