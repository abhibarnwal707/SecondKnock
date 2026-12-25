"""Applies the state machine's decisions: stores, sends and queues writes."""
from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock, db
from app.agent import machine
from app.agent.language import opening_language
from app.agent.masking import mask
from app.brands import brand
from app.config import get_settings
from app.models import Conversation, Message, Shipment, Tenant
from app.runtime import runtime
from app.security import encrypt, key_hash, phone_hash
from app.services.send import add_event, opted_out, send, send_template, tone_for
from app.tms import outbox
from app.tms.errors import TmsRejected, TmsUnavailable

log = logging.getLogger("app.conversation")
MAX_TEXT = 2000


async def get_tenant(session: AsyncSession, api_key: str, is_eval: bool) -> Tenant:
    digest = key_hash(api_key)
    tenant = await session.scalar(select(Tenant).where(Tenant.key_hash == digest))
    if tenant is None:
        await session.execute(insert(Tenant).values(key_hash=digest, key_encrypted=encrypt(api_key), is_eval=is_eval, sync={}).on_conflict_do_nothing())
        tenant = await session.scalar(select(Tenant).where(Tenant.key_hash == digest))
    assert tenant
    if tenant.is_eval and not is_eval:
        tenant.is_eval = False
    return tenant


def _when(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat((value or "").replace("Z", "+00:00"))
    except ValueError:
        return None


async def save_ndr(session: AsyncSession, tenant: Tenant, row: dict, source: str = "tms") -> tuple[Shipment, bool]:
    """Insert or refresh one NDR. Returns (shipment, is_new). The raw phone number stops here."""
    customer, addr = row.get("customer") or {}, row.get("address") or {}
    phone = str(customer.get("phone") or row["awb"])
    values = {
        "brand": row.get("brand") or "", "reason_code": row.get("reason_code") or "CUSTOMER_NOT_REACHABLE", "courier_remark": row.get("courier_remark") or "",
        "attempt_no": row.get("attempt_no") or 1, "attempted_at": _when(row.get("attempted_at")), "cod_amount": row.get("cod_amount") or 0,
        "item_name": ", ".join(i.get("name", "") for i in row.get("items") or [])[:160], "customer_name": customer.get("name") or "",
        "preferred_language": customer.get("preferred_language"), "phone_hash": phone_hash(phone), "phone_last2": phone[-2:],
    }
    first = {"tenant_id": tenant.id, "ndr_id": row["ndr_id"], "awb": row["awb"], "source": source, "payment_mode": row.get("payment_mode") or "COD",
             "line1": addr.get("line1") or "", "landmark": addr.get("landmark") or "", "city": addr.get("city") or "", "pincode": addr.get("pincode") or ""}
    new_id = await session.scalar(insert(Shipment).values(**values, **first).on_conflict_do_nothing().returning(Shipment.id))
    ship = await session.scalar(select(Shipment).where(Shipment.tenant_id == tenant.id, Shipment.ndr_id == row["ndr_id"]))
    assert ship
    if new_id:
        add_event(session, ship, "ndr_received", reason=ship.reason_code, attempt=ship.attempt_no)
    return ship, bool(new_id)


async def open_rescue(session: AsyncSession, ship: Shipment, is_eval: bool = False) -> Conversation | None:
    """Start the rescue chat. None if the customer opted out."""
    if await opted_out(session, ship):
        return None
    b = brand(ship.brand)
    conv = Conversation(token=secrets.token_urlsafe(24), tenant_id=ship.tenant_id, shipment_id=ship.id, is_eval=is_eval,
                        language=opening_language(ship.preferred_language, ship.city, b.languages),
                        slots={"ask": machine.FIRST_QUESTION.get(ship.reason_code, "want")})
    session.add(conv)
    await session.flush()
    add_event(session, ship, "conversation_started", conv, "bot", stage="rescue", language=conv.language)
    await send_template(session, conv, ship, machine.opening(ship.reason_code, ship.courier_remark), brand=ship.brand or "your order", item=ship.item_name or "parcel")
    return conv


async def _check_pincode(tenant: Tenant, pincode: str) -> bool | None:
    if pincode in runtime.pincodes:
        return runtime.pincodes[pincode]
    try:
        r = await runtime.tms(tenant).pincode(pincode, timeout=12)
    except (TmsUnavailable, TmsRejected):
        return None  # the address write itself will reject a bad pincode
    if len(runtime.pincodes) > 5000:
        runtime.pincodes.clear()
    runtime.pincodes[pincode] = bool(r.get("serviceable"))
    return runtime.pincodes[pincode]


async def receive(conversation_id: str, text: str, deadline_seconds: float) -> list[str]:
    """Handle one customer message from start to finish. Returns the bot's replies.

    Replies come back once the TMS write is finished, or at the deadline with "we are recording it".
    """
    deadline = asyncio.get_running_loop().time() + deadline_seconds
    text = text.replace("\x00", "")[:MAX_TEXT]
    async with runtime.lock(conversation_id):
        async with db.session() as s:
            conv = await s.get(Conversation, conversation_id)
            assert conv
            ship = await s.get(Shipment, conv.shipment_id)
            tenant = await s.get(Tenant, conv.tenant_id)
            assert ship and tenant
            incoming = Message(conversation_id=conv.id, sender="customer", text=text)
            s.add(incoming)
            conv.customer_replied_at = clock.now()
            add_event(s, ship, "message_received", conv, "customer", characters=len(text))
            silent = await opted_out(s, ship)
            done = await outbox.live_rows(s, ship)
            await s.commit()
            last_id = incoming.id
        runtime.notify(conversation_id)
        if silent:
            return []

        b = brand(ship.brand)
        booked = next((r for r in done if r.action == "reattempt" and r.status == "confirmed"), None)

        async def read(raw: str, question: str):
            return await runtime.classifier().read(mask(raw, ship.customer_name, ship.awb), question, ship.reason_code, conversation_id)

        async def check(pincode: str):
            return await _check_pincode(tenant, pincode)

        ctx = machine.Context(
            reason=ship.reason_code, language=conv.language, state=conv.state, slots=conv.slots, proposal=conv.proposal, now=clock.now_ist(),
            city=ship.city, pincode=ship.pincode, line1=ship.line1, landmark=ship.landmark, done=frozenset(r.action for r in done),
            booked=(booked.payload["date"], booked.payload["slot"]) if booked else None,
            allowed=frozenset(b.allowed_actions), languages=tuple(b.languages), ops_contact=get_settings().ops_contact,
            human_reason=conv.needs_human_reason, check_pincode=check, read=read)
        paused = conv.bot_paused
        if paused and not machine.intents.is_opt_out(machine.normalise(text)):
            return []
        decision = await machine.handle(ctx, text)  # may call the TMS or LLM, so no transaction is open here

        wrote = await _apply(conversation_id, decision)
        if wrote:
            finished = await outbox.run_for(conversation_id, deadline)
            if not finished and not decision.opt_out:
                async with db.session() as s:
                    conv, ship = await _load(s, conversation_id)
                    if conv.state == "writing":
                        await send_template(s, conv, ship, "recording")
                    await s.commit()
        runtime.notify(conversation_id)
        async with db.session() as s:
            return list(await s.scalars(select(Message.text).where(
                Message.conversation_id == conversation_id, Message.id > last_id, Message.sender == "bot").order_by(Message.id)))


async def _load(s: AsyncSession, conversation_id: str) -> tuple[Conversation, Shipment]:
    conv = await s.scalar(select(Conversation).where(Conversation.id == conversation_id).with_for_update())
    assert conv
    ship = await s.get(Shipment, conv.shipment_id)
    assert ship
    return conv, ship


async def _apply(conversation_id: str, d: machine.Decision) -> bool:
    """Save the decision in one transaction. Returns True if a TMS write was queued."""
    async with db.session() as s:
        conv, ship = await _load(s, conversation_id)
        if d.opt_out:
            # Blocked on our side first, so a TMS failure cannot let another message out.
            await send(s, conv, ship, machine.text_of(d.replies[0], conv.language, tone_for(conv, ship)), key="opted_out")
            await outbox.add_opt_out(s, conv, ship)
            conv.state, conv.proposal, conv.needs_human_reason = "opted_out", None, None
            conv.outcome = conv.outcome or "opt_out"
            add_event(s, ship, "opted_out", conv, "customer")
            await outbox.enqueue(s, conv, ship, "opt_out", {})
            await s.commit()
            return True
        if conv.bot_paused:  # someone took over while the reply was being prepared
            add_event(s, ship, "bot_reply_dropped", conv, reason="the desk took over")
            await s.commit()
            return False
        conv.language, conv.slots, conv.proposal = d.language, d.slots, d.proposal
        for kind, detail in d.events:
            add_event(s, ship, kind, conv, "customer" if kind == "customer_confirmed" else "bot", **detail)
        replies = d.replies
        conv.state = d.state
        if d.writes:
            async with s.begin_nested() as savepoint:
                rows = [await outbox.enqueue(s, conv, ship, action, payload) for action, payload in d.writes]
                if not all(rows):
                    await savepoint.rollback()
            if not all(rows):  # another chat for the same parcel got there first
                conv.state, d.human, d.writes = "needs_human", "Asked to change a recorded request", []
                replies = [("handoff_change", {})]
        if d.human:
            conv.needs_human_reason = d.human
            add_event(s, ship, "handoff", conv, "bot", reason=d.human)
        elif conv.needs_human_reason and conv.state not in ("needs_human",):
            conv.needs_human_reason = None  # the customer answered after all
        for reply in replies:
            await send(s, conv, ship, machine.text_of(reply, conv.language, tone_for(conv, ship)), key=reply[0])
        await s.commit()
        return bool(d.writes)
