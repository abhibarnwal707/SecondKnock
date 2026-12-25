"""Test hooks. Paths and shapes are fixed by the problem statement. They run the same code as production."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from app import db
from app.config import get_settings
from app.models import Conversation, Message, Shipment, Tenant
from app.runtime import runtime
from app.services import conversation as service
from app.services.send import opted_out
from app.tms.errors import TmsNotFound, TmsRejected, TmsUnauthorized, TmsUnavailable

# Long enough to wait out a full rate-limit window. Answering "try again" sooner would only fail the caller.
START_SECONDS = 65


def enabled() -> None:
    if not get_settings().eval_hooks_enabled:
        raise HTTPException(404, "Not found")


router = APIRouter(prefix="/api/eval", dependencies=[Depends(enabled)])


class Start(BaseModel):
    awb: str = Field(min_length=1, max_length=64)
    tms_api_key: str = Field(min_length=1, max_length=300)


class Incoming(BaseModel):
    text: str = Field(max_length=5000)


def shape(texts: list[str]) -> list[dict[str, str]]:
    return [{"text": t} for t in texts]


@router.post("/conversations")
async def start(body: Start) -> dict:
    awb, key = body.awb.strip(), body.tms_api_key.strip()
    async with db.session() as s:
        tenant = await service.get_tenant(s, key, is_eval=True)
        await s.commit()
    try:
        row = await runtime.tms(tenant).ndr_by_awb(awb, timeout=START_SECONDS)
    except TmsUnauthorized:
        async with db.session() as s:  # do not keep a key that does not work
            if not await s.scalar(select(Shipment.id).where(Shipment.tenant_id == tenant.id).limit(1)):
                await s.execute(delete(Tenant).where(Tenant.id == tenant.id))
                await s.commit()
        runtime.clients.pop(tenant.id, None)
        raise HTTPException(401, "The TMS did not accept this key") from None
    except TmsNotFound:
        raise HTTPException(404, "No NDR for this AWB") from None
    except (TmsUnavailable, TmsRejected):
        raise HTTPException(503, "The TMS is not responding. Please try again") from None
    async with runtime.lock(f"start:{tenant.id}:{awb}"), db.session() as s:
        ship, _ = await service.save_ndr(s, tenant, row)
        conv = await s.scalar(select(Conversation).where(Conversation.shipment_id == ship.id, Conversation.is_eval).order_by(Conversation.created_at.desc()).limit(1))
        if await opted_out(s, ship):
            if conv is None:
                conv = Conversation(token=uuid.uuid4().hex, tenant_id=tenant.id, shipment_id=ship.id, is_eval=True, state="opted_out")
                s.add(conv)
            await s.commit()
            return {"conversation_id": conv.id, "messages": []}
        if conv is None or conv.customer_replied_at:
            conv = await service.open_rescue(s, ship, is_eval=True)
            assert conv
        await s.commit()
        texts = await s.scalars(select(Message.text).where(Message.conversation_id == conv.id, Message.sender == "bot").order_by(Message.id))
        return {"conversation_id": conv.id, "messages": shape(list(texts))}


@router.post("/conversations/{conversation_id}/messages")
async def message(conversation_id: str, body: Incoming) -> dict:
    async with db.session() as s:
        conv = await s.get(Conversation, conversation_id[:36])
        if conv is None or not conv.is_eval or conv.id != conversation_id:
            raise HTTPException(404, "No such conversation")
    return {"messages": shape(await service.receive(conversation_id, body.text, get_settings().eval_deadline_seconds))}
