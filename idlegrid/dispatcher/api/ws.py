"""Live updates for the dashboard."""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.exc import OperationalError

from idlegrid.db.engine import DatabaseUnavailable
from idlegrid.dispatcher.errors import ApiError

router = APIRouter()
logger = logging.getLogger("idlegrid.dispatcher.ws")

PUSH_INTERVAL_SEC = 1.0
CLOSE_BAD_TOKEN = 4401


@router.websocket("/ws/v1/telemetry")
async def telemetry(websocket: WebSocket, token: str = "") -> None:
    """Sends a TelemetrySnapshot every second. Browsers can't set headers here, hence ?token=."""
    grid = websocket.app.state.grid
    await websocket.accept()
    try:
        await run_in_threadpool(grid.tokens.user_for, token)
        while True:
            await websocket.send_text(await run_in_threadpool(grid.telemetry.snapshot_json))
            await asyncio.sleep(PUSH_INTERVAL_SEC)
    except ApiError:
        await websocket.close(code=CLOSE_BAD_TOKEN)
    except (DatabaseUnavailable, OperationalError):
        await websocket.close(code=1013)  # "try again later"; the dashboard reconnects
    except (WebSocketDisconnect, RuntimeError):
        pass  # the dashboard was closed
