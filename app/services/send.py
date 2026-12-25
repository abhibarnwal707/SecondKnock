"""The only way a message leaves the system. It checks the opt-out list right before sending."""
from __future__ import annotations

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock
from app.agent.templates import render
from app.brands import brand
from app.models import Conversation, Event, Message, OptOut, Shipment


async def opted_out(db: AsyncSession, ship: Shipment) -> bool:
    return bool(await db.scalar(select(exists().where(
        OptOut.tenant_id == ship.tenant_id, OptOut.phone_hash == ship.phone_hash, OptOut.scope_awb.in_(["", ship.awb])))))


def add_event(db: AsyncSession, ship: Shipment, kind: str, conv: Conversation | None = None, actor: str = "system", **detail) -> None:
    db.add(Event(tenant_id=ship.tenant_id, awb=ship.awb, conversation_id=conv.id if conv else None, type=kind, actor=actor, detail=detail))


async def send(db: AsyncSession, conv: Conversation, ship: Shipment, text: str, *, sender: str = "bot", key: str | None = None, actor: str = "bot") -> bool:
    """Returns False if the customer opted out, or a person has taken over and this is the bot."""
    if key != "opted_out" and await opted_out(db, ship):
        return False
    if sender == "bot" and conv.bot_paused and key != "opted_out":
        return False
    db.add(Message(conversation_id=conv.id, sender=sender, text=text, template_key=key))
    now = clock.now()
    conv.first_contacted_at = conv.first_contacted_at or now
    if sender == "bot":
        conv.last_bot_at = now
    add_event(db, ship, "message_sent", conv, actor, template=key or "typed by the desk")
    await db.flush()
    return True


def tone_for(conv: Conversation, ship: Shipment) -> str:
    """Test-hook chats always use the standard wording."""
    return "friendly" if conv.is_eval else brand(ship.brand).tone


async def send_template(db: AsyncSession, conv: Conversation, ship: Shipment, key: str, **params) -> bool:
    return await send(db, conv, ship, render(key, conv.language, tone_for(conv, ship), **params), key=key)
