from __future__ import annotations

import asyncio
import hmac

from fastapi import APIRouter, HTTPException, Request

from app.config import get_settings
from app.tms import poller

router = APIRouter()
_tasks: set[asyncio.Task] = set()


def _find_awb(value, depth: int = 0) -> str | None:
    """The payload format is not documented, so look for an "awb" field."""
    if depth > 4:
        return None
    if isinstance(value, dict):
        if isinstance(value.get("awb"), str):
            return value["awb"][:64]
        value = list(value.values())
    if isinstance(value, list):
        return next((found for v in value[:20] if (found := _find_awb(v, depth + 1))), None)
    return None


@router.post("/webhooks/tms/{secret}", status_code=202)
async def tms_webhook(secret: str, request: Request) -> dict:
    expected = get_settings().webhook_secret
    if not expected or not hmac.compare_digest(secret.encode(), expected.encode()):
        raise HTTPException(404, "Not found")
    if len(_tasks) >= 20 or int(request.headers.get("content-length") or 0) > 50_000:
        return {"ok": True}  # the poller will pick it up
    try:
        awb = _find_awb(await request.json())
    except ValueError:
        awb = None
    if awb:
        task = asyncio.create_task(poller.hint(awb))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    return {"ok": True}
