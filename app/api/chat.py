"""The customer's page. The long random token is the only way in."""
from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import db
from app.models import Conversation, Message, Shipment
from app.services import conversation as service

router = APIRouter(prefix="/api/chat")
CHAT_DEADLINE = 10
_recent: dict[str, deque[float]] = defaultdict(deque)


class Incoming(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


async def _find(token: str) -> tuple[Conversation, Shipment]:
    async with db.session() as s:
        conv = await s.scalar(select(Conversation).where(Conversation.token == token[:64]))
        if conv is None or conv.is_eval:
            raise HTTPException(404, "This chat link is not valid")
        ship = await s.get(Shipment, conv.shipment_id)
        assert ship
        return conv, ship


@router.get("/{token}")
async def read(token: str) -> dict:
    conv, ship = await _find(token)
    async with db.session() as s:
        rows = await s.scalars(select(Message).where(Message.conversation_id == conv.id).order_by(Message.id))
        return {"brand": ship.brand, "language": conv.language, "with_person": conv.bot_paused, "opted_out": conv.state == "opted_out",
                "messages": [{"id": m.id, "mine": m.sender == "customer", "text": m.text, "at": m.created_at.isoformat()} for m in rows]}


@router.post("/{token}/messages")
async def write(token: str, body: Incoming) -> dict:
    conv, _ = await _find(token)
    q, now = _recent[conv.id], time.monotonic()
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= 20:
        raise HTTPException(429, "Too many messages. Please wait a minute")
    q.append(now)
    await service.receive(conv.id, body.text, CHAT_DEADLINE)
    return await read(token)
