"""Laptops, the logged-in user, and overall totals (PRD Appendix B.2)."""

from __future__ import annotations

import time
from typing import Annotated

from fastapi import APIRouter, Query

from idlegrid.common.models import ExperimentSummary, NodeView, UserView
from idlegrid.db.analytics import period_summary
from idlegrid.db.repositories import nodes
from idlegrid.db.repositories.rows import UserRow
from idlegrid.dispatcher.deps import CurrentUser, Grid, GridDep
from idlegrid.dispatcher.errors import ApiError, forbidden, not_found
from idlegrid.dispatcher.services.views import node_views

router = APIRouter(prefix="/api/v1", tags=["nodes"])

DAY_SEC = 86_400


@router.get("/me")
def who_am_i(user: CurrentUser) -> UserView:
    return UserView(user_id=user.user_id, display_name=user.display_name, is_admin=user.is_admin)


@router.get("/nodes")
def list_nodes(grid: GridDep, _: CurrentUser) -> list[NodeView]:
    with grid.engine.connect() as conn:
        return node_views(conn, nodes.list_all(conn), grid.node_service.latest_metrics)


@router.get("/nodes/{node_id}")
def get_node(node_id: str, grid: GridDep, _: CurrentUser) -> NodeView:
    with grid.engine.connect() as conn:
        node = nodes.get(conn, node_id)
        if node is None:
            raise not_found("Laptop")
        return node_views(conn, [node], grid.node_service.latest_metrics)[0]


def _set_accepting(node_id: str, accepting: bool, grid: Grid, user: UserRow) -> NodeView:
    with grid.engine.begin() as conn:
        node = nodes.get(conn, node_id, lock=True)
        if node is None:
            raise not_found("Laptop")
        if node.owner_user_id != user.user_id and not user.is_admin:
            raise forbidden("Only the laptop's owner or an admin can do this")
        nodes.set_accepting(conn, node_id, accepting)
    return get_node(node_id, grid, user)


@router.post("/nodes/{node_id}/drain")
def drain_node(node_id: str, grid: GridDep, user: CurrentUser) -> NodeView:
    """Give this laptop no new jobs. A job already on it keeps running."""
    return _set_accepting(node_id, False, grid, user)


@router.post("/nodes/{node_id}/undrain")
def undrain_node(node_id: str, grid: GridDep, user: CurrentUser) -> NodeView:
    return _set_accepting(node_id, True, grid, user)


@router.get("/metrics/summary")
def metrics_summary(
    grid: GridDep,
    _: CurrentUser,
    start: Annotated[float | None, Query(alias="from")] = None,
    end: Annotated[float | None, Query(alias="to")] = None,
) -> ExperimentSummary:
    """Totals for jobs submitted between two times (epoch seconds); the last 24 hours by default."""
    end = end or time.time()
    start = end - DAY_SEC if start is None else start
    if start >= end:
        raise ApiError(400, "bad_period", "from must be before to")
    with grid.engine.connect() as conn:
        return period_summary(conn, start, end)
