from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import db
from app.agent.templates import load
from app.api import chat, health, ops, webhooks
from app.api import eval as eval_api
from app.brands import brand
from app.config import ROOT, get_settings
from app.logging import setup_logging
from app.runtime import runtime
from app.services import reminders
from app.tms import outbox, poller

log = logging.getLogger("app")
DIST = ROOT / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_settings()
    setup_logging()
    brand("")  # read the brand file and templates now, so a mistake stops the start
    load()
    jobs = [outbox.worker(), reminders.loop()]
    if get_settings().poller_enabled:
        jobs += [poller.poll_loop(), poller.outreach_loop()]
    tasks = [asyncio.create_task(j) for j in jobs]
    log.info("started")
    yield
    runtime.closing = True
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await db.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="SecondKnock", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(health.router)
    for r in (eval_api.router, chat.router, ops.public, ops.router, webhooks.router):
        app.include_router(r)

    if (DIST / "assets").exists():
        app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        if path.startswith(("api/", "webhooks/")) or not (DIST / "index.html").exists():
            return JSONResponse({"detail": "Not found"}, status_code=404)
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
