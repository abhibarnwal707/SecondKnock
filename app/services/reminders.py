"""One reminder, then the desk. Never for eval chats, paused chats or anyone who opted out."""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from sqlalchemy import select

from app import clock, db
from app.config import get_settings
from app.models import Conversation, Shipment
from app.runtime import runtime
from app.services.send import add_event, opted_out, send_template

log = logging.getLogger("app.reminders")
WAITING = ("opened", "collecting", "confirming")


def _waiting():
    """Chats where the bot spoke last and is waiting for the customer."""
    return select(Conversation.id).where(
        Conversation.state.in_(WAITING), Conversation.is_eval.is_(False), Conversation.bot_paused.is_(False), Conversation.stage == "rescue",
        (Conversation.customer_replied_at.is_(None)) | (Conversation.customer_replied_at <= Conversation.last_bot_at))


async def tick() -> tuple[int, int]:
    s_, now = get_settings(), clock.now()
    remind_before, hand_before = now - timedelta(minutes=s_.reminder_after_minutes), now - timedelta(minutes=s_.handoff_after_minutes)
    async with db.session() as s:
        remind = list(await s.scalars(_waiting().where(Conversation.reminder_sent_at.is_(None), Conversation.last_bot_at <= remind_before).limit(100)))
        # After the reminder went out and nobody answered. If they answered and then went quiet, there is no second reminder.
        hand = list(await s.scalars(_waiting().where(Conversation.reminder_sent_at.is_not(None), Conversation.last_bot_at <= hand_before).limit(100)))
    sent = handed = 0
    for conv_id in remind + hand:
        async with runtime.lock(conv_id), db.session() as s:
            # Look again now that we hold the lock: the customer may have just replied.
            still = await s.scalar(_waiting().where(Conversation.id == conv_id))
            conv = await s.scalar(select(Conversation).where(Conversation.id == conv_id).with_for_update())
            if not still or conv is None or conv.last_bot_at is None:
                continue
            ship = await s.get(Shipment, conv.shipment_id)
            assert ship
            if await opted_out(s, ship):
                conv.state = "opted_out"
            elif conv.reminder_sent_at is None and conv.last_bot_at <= remind_before:
                if await send_template(s, conv, ship, "reminder", brand=ship.brand, item=ship.item_name or "parcel"):
                    conv.reminder_sent_at = clock.now()
                    add_event(s, ship, "reminder_sent", conv, "bot")
                    sent += 1
            elif conv.reminder_sent_at is not None and conv.last_bot_at <= hand_before:
                conv.state, conv.needs_human_reason = "no_reply", "No reply after one reminder"
                add_event(s, ship, "handoff", conv, "bot", reason=conv.needs_human_reason)
                handed += 1
            await s.commit()
        runtime.notify(conv_id)
    return sent, handed


async def loop() -> None:
    while True:
        try:
            await tick()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("reminder loop error")
        await asyncio.sleep(20)
