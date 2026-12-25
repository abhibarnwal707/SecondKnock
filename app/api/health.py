from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.tms.poller import lag_seconds

router = APIRouter()


@router.api_route("/healthz", methods=["GET", "HEAD"])
async def healthz(response: Response, db: AsyncSession = Depends(get_session)) -> dict:
    """Process and database only. It must not call the TMS. The query also keeps a free database active."""
    try:
        await db.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception:
        response.status_code = 503
        return {"status": "database unavailable"}


@router.get("/readyz")
async def readyz(response: Response, db: AsyncSession = Depends(get_session)) -> dict:
    """Adds how far behind the poller is and how many TMS writes are waiting."""
    try:
        backlog = await db.scalar(text("SELECT count(*) FROM outbox WHERE status IN ('pending', 'sending', 'unknown')"))
        return {"status": "ok", "outbox_backlog": backlog, "seconds_since_last_sync": await lag_seconds()}
    except Exception:
        response.status_code = 503
        return {"status": "database unavailable"}
