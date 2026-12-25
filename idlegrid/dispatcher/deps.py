"""Shared objects and login checks that the endpoints receive from FastAPI."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends, Header, Request
from sqlalchemy import Engine

from idlegrid.db.repositories import users
from idlegrid.db.repositories.rows import UserRow
from idlegrid.dispatcher.config import DispatcherConfig
from idlegrid.dispatcher.errors import ApiError, forbidden
from idlegrid.dispatcher.scheduler import Scheduler
from idlegrid.dispatcher.services.blob_store import BlobStore
from idlegrid.dispatcher.services.job_service import JobService
from idlegrid.dispatcher.services.node_service import NodeService
from idlegrid.dispatcher.services.oracle_client import OracleClient
from idlegrid.dispatcher.services.telemetry import Telemetry

if TYPE_CHECKING:
    from idlegrid.devtools.fake_agents import FakeFleet
    from idlegrid.hpo.controller import HpoController

TOKEN_CACHE_SEC = 60.0


class TokenChecker:
    """Finds the user behind a token, remembering the answer for a minute."""

    def __init__(self, engine: Engine):
        self.engine = engine
        self._cache: dict[str, tuple[float, UserRow]] = {}
        self._lock = threading.Lock()

    def user_for(self, token: str) -> UserRow:
        with self._lock:
            cached = self._cache.get(token)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        with self.engine.connect() as conn:
            user = users.get_user_by_token(conn, token) if token else None
        if user is None:
            raise ApiError(401, "invalid_token", "Missing or unknown token")
        with self._lock:
            self._cache[token] = (time.monotonic() + TOKEN_CACHE_SEC, user)
        return user


@dataclass
class Grid:
    """Everything the running Dispatcher consists of. Built once in app.py."""

    cfg: DispatcherConfig
    engine: Engine
    blobs: BlobStore
    tokens: TokenChecker
    oracle: OracleClient
    scheduler: Scheduler
    node_service: NodeService
    job_service: JobService
    telemetry: Telemetry
    hpo: HpoController
    fleet: FakeFleet | None = field(default=None)  # simulated laptops, development only


def get_grid(request: Request) -> Grid:
    return request.app.state.grid


GridDep = Annotated[Grid, Depends(get_grid)]


def current_user(grid: GridDep, authorization: Annotated[str, Header()] = "") -> UserRow:
    scheme, _, token = authorization.partition(" ")
    return grid.tokens.user_for(token.strip() if scheme.lower() == "bearer" else "")


CurrentUser = Annotated[UserRow, Depends(current_user)]


def admin_user(user: CurrentUser) -> UserRow:
    if not user.is_admin:
        raise forbidden("This needs an admin token")
    return user


AdminUser = Annotated[UserRow, Depends(admin_user)]
