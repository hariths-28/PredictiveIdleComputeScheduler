"""Builds the Dispatcher: the API, the dashboard and the background scheduler in one process."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from idlegrid import __version__
from idlegrid.common.models import ErrorResponse
from idlegrid.common.paths import DASHBOARD_DIR
from idlegrid.db.engine import DatabaseUnavailable, get_engine
from idlegrid.db.migrate import apply_migrations
from idlegrid.db.optuna_storage import get_optuna_storage
from idlegrid.dispatcher.api import admin, agents, hpo, jobs, nodes, ws
from idlegrid.dispatcher.config import DispatcherConfig, load_config
from idlegrid.dispatcher.deps import Grid, TokenChecker
from idlegrid.dispatcher.errors import ApiError
from idlegrid.dispatcher.scheduler import Scheduler
from idlegrid.dispatcher.services.blob_store import BlobStore
from idlegrid.dispatcher.services.job_service import JobService
from idlegrid.dispatcher.services.node_service import NodeService
from idlegrid.dispatcher.services.oracle_client import OracleClient
from idlegrid.dispatcher.services.telemetry import Telemetry
from idlegrid.hpo.controller import HpoController

logger = logging.getLogger("idlegrid.dispatcher")


def build_grid(cfg: DispatcherConfig, engine: Engine) -> Grid:
    blobs = BlobStore(cfg.server.data_dir)
    oracle = OracleClient.from_config(engine, cfg.oracle)
    job_service = JobService(engine, cfg, blobs)
    controller = HpoController(engine, job_service, blobs, get_optuna_storage)
    scheduler = Scheduler(engine, cfg, oracle, hpo_tick=controller.tick)
    job_service.wake_scheduler = scheduler.wake
    node_service = NodeService(engine, cfg, oracle.cached, scheduler.wake)
    return Grid(
        cfg=cfg,
        engine=engine,
        blobs=blobs,
        tokens=TokenChecker(engine),
        oracle=oracle,
        scheduler=scheduler,
        node_service=node_service,
        job_service=job_service,
        telemetry=Telemetry(engine, cfg, node_service, controller.study_views),
        hpo=controller,
    )


def create_app(cfg: DispatcherConfig | None = None, engine: Engine | None = None) -> FastAPI:
    cfg = cfg or load_config()
    engine = engine or get_engine()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        for version in apply_migrations(engine):
            logger.info("Applied database migration %s", version)
        grid: Grid = app.state.grid
        grid.scheduler.start()
        if cfg.dev.sim_nodes > 0:
            from idlegrid.devtools.fake_agents import start_fleet

            grid.fleet = start_fleet(engine, cfg)
        yield
        if grid.fleet:
            grid.fleet.stop()
        grid.scheduler.stop()

    app = FastAPI(title="IdleGrid Dispatcher", version=__version__, lifespan=lifespan)
    app.state.grid = build_grid(cfg, engine)
    for module in (agents, jobs, nodes, hpo, admin, ws):
        app.include_router(module.router)
    app.mount("/static", StaticFiles(directory=DASHBOARD_DIR / "static"), name="static")
    _add_error_handlers(app)

    @app.get("/", include_in_schema=False)
    def dashboard() -> FileResponse:
        return FileResponse(DASHBOARD_DIR / "templates" / "index.html")

    @app.get("/healthz")
    def healthz() -> dict:
        """No login needed: used by the network test and by agents to check the address."""
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            db = "ok"
        except (DatabaseUnavailable, OperationalError):
            db = "down"
        last_tick = app.state.grid.scheduler.last_tick_at
        return {
            "status": "ok" if db == "ok" else "degraded",
            "service": "idlegrid-dispatcher",
            "db": db,
            "scheduler_last_tick_age_sec": time.time() - last_tick if last_tick else None,
            "version": __version__,
        }

    return app


def _add_error_handlers(app: FastAPI) -> None:
    """Every error leaves the API in the same shape: ErrorResponse."""

    def respond(status: int, error: str, message: str, details: dict | None = None) -> JSONResponse:
        body = ErrorResponse(error=error, message=message, details=details)
        return JSONResponse(body.model_dump(mode="json"), status_code=status)

    @app.exception_handler(ApiError)
    def api_error(request: Request, exc: ApiError) -> JSONResponse:
        return respond(exc.status_code, exc.error, exc.message)

    @app.exception_handler(RequestValidationError)
    def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        problems = [{"where": ".".join(map(str, e["loc"])), "problem": e["msg"]} for e in exc.errors()]
        return respond(422, "invalid_request", "The request has invalid fields", {"problems": problems})

    @app.exception_handler(DatabaseUnavailable)
    @app.exception_handler(OperationalError)
    def database_down(request: Request, exc: Exception) -> JSONResponse:
        logger.error("Database unavailable during %s %s", request.method, request.url.path)
        return respond(503, "database_unavailable", "The database can't be reached right now")
