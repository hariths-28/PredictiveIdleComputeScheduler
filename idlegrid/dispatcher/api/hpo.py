"""Hyperparameter studies (PRD Appendix B.2)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile
from pydantic import ValidationError

from idlegrid.common.models import StudySpec, StudyView
from idlegrid.dispatcher.deps import CurrentUser, GridDep
from idlegrid.dispatcher.errors import ApiError

router = APIRouter(prefix="/api/v1/hpo/studies", tags=["hpo"])


@router.post("", status_code=201)
def create_study(
    grid: GridDep,
    user: CurrentUser,
    spec: Annotated[str, Form()],
    bundle: Annotated[UploadFile, File()],
) -> StudyView:
    try:
        parsed = StudySpec.model_validate_json(spec)
    except ValidationError as e:
        raise ApiError(422, "invalid_spec", str(e)) from e
    return grid.hpo.create_study(parsed, bundle.file, user)


@router.get("")
def list_studies(grid: GridDep, _: CurrentUser) -> list[StudyView]:
    with grid.engine.connect() as conn:
        return grid.hpo.study_views(conn)


@router.get("/{study_id}")
def get_study(study_id: str, grid: GridDep, _: CurrentUser) -> StudyView:
    return grid.hpo.get_study(study_id)


@router.post("/{study_id}/cancel")
def cancel_study(study_id: str, grid: GridDep, user: CurrentUser) -> StudyView:
    return grid.hpo.cancel_study(study_id, user)
