"""The desk's API. Every write goes through the same outbox and guards as the bot."""
from __future__ import annotations

import asyncio
import hmac
import json
import re
import time
from collections import deque
from datetime import date as Day

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select, update
from sqlalchemy.orm import aliased

from app import clock, db
from app.agent import dates, machine
from app.agent.address import city_for, valid_pincode
from app.config import get_settings
from app.models import Conversation, Event, Message, Outbox, Shipment, Tenant
from app.runtime import runtime
from app.security import read_session, sign_session
from app.services import conversation as service
from app.services.metrics import metrics
from app.services.send import add_event, opted_out, send
from app.tms import outbox, poller
from app.tms.errors import TmsRejected, TmsUnavailable

COOKIE = "desk"
PROMISE = re.compile(r"discount|refund|cash ?back|\bfree\b|guarantee|coupon|\boffer\b|% ?off|muft|छूट|रिफंड|रिफ़ंड|मुफ़्त|मुफ्त|फ्री|गारंटी|कैशबैक|தள்ளுபடி|இலவச|ரீஃபண்ட்|பணம் திரும்ப|உத்தரவாத|கூப்பன்", re.I)
_failures: deque[float] = deque()


async def operator(desk: str | None = Cookie(None)) -> str:
    name = read_session(desk)
    if not name:
        raise HTTPException(401, "Please sign in")
    return name


public = APIRouter(prefix="/api/ops")
router = APIRouter(prefix="/api/ops", dependencies=[Depends(operator)])


class Login(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    password: str = Field(max_length=200)


class DeskMessage(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    confirm: bool = False


class Action(BaseModel):
    action: str = Field(pattern="^(reattempt|address|prepaid|rto)$")
    date: Day | None = None
    slot: str | None = Field(None, pattern="^(morning|afternoon|evening)$")
    line1: str = Field("", max_length=200)
    landmark: str = Field("", max_length=120)
    city: str = Field("", max_length=60)
    pincode: str = Field("", max_length=10)


class Demo(BaseModel):
    reason: str = Field(pattern="^(CUSTOMER_NOT_REACHABLE|FUTURE_DELIVERY_REQUESTED|ADDRESS_ISSUE|COD_NOT_READY|CUSTOMER_REFUSED)$")
    language: str = Field(pattern="^(en|hinglish|hi|ta)$")


@public.post("/login")
async def login(body: Login, response: Response) -> dict:
    now = time.monotonic()
    while _failures and now - _failures[0] > 60:
        _failures.popleft()
    if len(_failures) >= 10:
        raise HTTPException(429, "Too many attempts. Please wait a minute")
    s = get_settings()
    if not hmac.compare_digest(body.password.encode(), s.ops_password.encode()):
        _failures.append(now)
        raise HTTPException(401, "That password is not right")
    name = " ".join(body.name.split())
    _start_session(response, name)
    return {"name": name}


def _start_session(response: Response, name: str) -> None:
    response.set_cookie(COOKIE, sign_session(name), httponly=True, samesite="strict", secure=get_settings().secure_cookies, max_age=12 * 3600, path="/")


@public.get("/me")
async def me(response: Response, desk: str | None = Cookie(None)) -> dict:
    """Who is signed in. With OPEN_DESK on, a visitor is let in as Guest without a password."""
    name, is_open = read_session(desk), get_settings().open_desk
    if not name:
        if not is_open:
            raise HTTPException(401, "Please sign in")
        name = "Guest"
        _start_session(response, name)
    return {"name": name, "open": is_open}


@public.post("/logout")
async def logout(response: Response) -> dict:
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


def _status(conv: Conversation | None) -> str:
    if conv is None:
        return "not_contacted"
    if conv.state == "opted_out":
        return "opted_out"
    if conv.needs_human_reason:
        return "needs_human"
    if conv.bot_paused:
        return "with_desk"
    return {"resolved": "resolved", "closed_polite": "closed", "writing": "writing"}.get(conv.state, "waiting")


STATUS_SQL = {
    "needs_human": (Conversation.needs_human_reason.is_not(None)) & (Conversation.state != "opted_out"),
    "with_desk": Conversation.bot_paused.is_(True) & (Conversation.state != "opted_out"),
    "waiting": Conversation.state.in_(["opened", "collecting", "confirming"]) & Conversation.needs_human_reason.is_(None) & Conversation.bot_paused.is_(False),
    "writing": Conversation.state == "writing",
    "resolved": (Conversation.state == "resolved") & Conversation.needs_human_reason.is_(None),
    "closed": Conversation.state == "closed_polite",
    "opted_out": Conversation.state == "opted_out",
    "not_contacted": Conversation.id.is_(None),
}


@router.get("/queue")
async def queue(status: str = "", reason: str = "", brand: str = "", language: str = "", city: str = "", awb: str = "", tests: bool = False, offset: int = 0, limit: int = 40) -> dict:
    newer = aliased(Conversation)
    latest = ~select(newer.id).where(newer.shipment_id == Conversation.shipment_id, newer.is_eval == Conversation.is_eval, newer.created_at > Conversation.created_at).exists()
    on = (Conversation.shipment_id == Shipment.id) & latest & (Conversation.is_eval == tests)
    base = select(Shipment, Conversation).join(Conversation, on, isouter=status == "not_contacted" or bool(awb))
    where = []
    if status in STATUS_SQL:
        where.append(STATUS_SQL[status])
    if status == "not_contacted" or awb:
        where.append(Shipment.tenant_id.in_(select(Tenant.id).where(Tenant.is_eval.is_(tests))))
    if reason:
        where.append(Shipment.reason_code == reason)
    if brand:
        where.append(Shipment.brand == brand)
    if city:
        where.append(Shipment.city == city)
    if language:
        where.append(Conversation.language == language)
    if awb:
        where.append(Shipment.awb.ilike("%" + re.sub(r"[%_\\]", "", awb.strip()) + "%"))
    base = base.where(*where)
    urgent = case(((Conversation.needs_human_reason.is_not(None)) & (Conversation.state != "opted_out"), 0), else_=1)
    async with db.session() as s:
        total = await s.scalar(select(func.count()).select_from(base.with_only_columns(Shipment.id).order_by(None).subquery()))
        rows = (await s.execute(base.order_by(urgent, Conversation.updated_at.desc().nulls_last(), Shipment.attempted_at.desc().nulls_last()).offset(max(0, offset)).limit(min(max(limit, 1), 100)))).all()
        ids = [c.id for _, c in rows if c]
        last: dict[str, Message] = {}
        if ids:
            newest = select(func.max(Message.id)).where(Message.conversation_id.in_(ids)).group_by(Message.conversation_id)
            last = {m.conversation_id: m for m in await s.scalars(select(Message).where(Message.id.in_(newest)))}
        booked = set(await s.scalars(select(Outbox.ndr_id).where(Outbox.ndr_id.in_([x.ndr_id for x, _ in rows]), Outbox.action == "reattempt", Outbox.status == "confirmed")))
        counts = {k: await s.scalar(select(func.count()).select_from(Conversation).where(Conversation.is_eval == tests, latest, STATUS_SQL[k])) for k in ("needs_human", "with_desk", "waiting", "resolved")}
    return {"total": total, "counts": counts, "rows": [{
        "shipment_id": x.id, "conversation_id": c.id if c else None, "awb": x.awb, "brand": x.brand, "item": x.item_name, "customer": x.customer_name, "city": x.city,
        "reason": x.reason_code, "language": c.language if c else None, "status": _status(c), "why": c.needs_human_reason if c else None, "attempts": x.attempt_no, "booked": x.ndr_id in booked,
        "simulated": x.source == "simulated", "updated_at": (c.updated_at if c else x.attempted_at or x.created_at).isoformat(),
        "last": {"sender": last[c.id].sender, "text": last[c.id].text[:140]} if c and c.id in last else None} for x, c in rows]}


@router.get("/filters")
async def filters() -> dict:
    async with db.session() as s:
        return {"brands": sorted(b for b in await s.scalars(select(Shipment.brand).distinct()) if b), "cities": sorted(c for c in await s.scalars(select(Shipment.city).distinct()) if c)}


async def _conversation(conversation_id: str) -> tuple[Conversation, Shipment]:
    async with db.session() as s:
        conv = await s.get(Conversation, conversation_id)
        if conv is None:
            raise HTTPException(404, "No such chat")
        ship = await s.get(Shipment, conv.shipment_id)
        assert ship
        return conv, ship


@router.get("/conversations/{conversation_id}")
async def detail(conversation_id: str) -> dict:
    conv, ship = await _conversation(conversation_id)
    async with db.session() as s:
        messages = list(await s.scalars(select(Message).where(Message.conversation_id == conv.id).order_by(Message.id)))
        events = list(await s.scalars(select(Event).where(Event.tenant_id == ship.tenant_id, Event.awb == ship.awb).order_by(Event.id)))
        writes = list(await s.scalars(select(Outbox).where(Outbox.tenant_id == ship.tenant_id, Outbox.ndr_id == ship.ndr_id).order_by(Outbox.id)))
        blocked = await opted_out(s, ship)
    proposal = None
    if conv.proposal:
        turn = machine.Turn(machine.Context(ship.reason_code, "en", conv.state, {}, conv.proposal, clock.now_ist()), "")
        proposal = machine.text_of(turn.confirm_reply(conv.proposal), "en")
    return {
        "id": conv.id, "token": conv.token, "status": _status(conv), "state": conv.state, "language": conv.language, "paused": conv.bot_paused, "paused_by": conv.paused_by,
        "why": conv.needs_human_reason, "proposal": proposal, "is_test": conv.is_eval, "opted_out": blocked, "reminder_sent_at": conv.reminder_sent_at.isoformat() if conv.reminder_sent_at else None,
        "days": [d.isoformat() for d in dates.valid_days(clock.now_ist())],
        "messages": [{"id": m.id, "sender": m.sender, "text": m.text, "at": m.created_at.isoformat()} for m in messages],
        "events": [{"id": e.id, "type": e.type, "actor": e.actor, "detail": e.detail, "at": e.created_at.isoformat()} for e in events],
        "writes": [{"action": w.action, "status": w.status, "attempts": w.attempts, "payload": w.payload, "error": w.last_error} for w in writes],
        "shipment": {"id": ship.id, "awb": ship.awb, "ndr_id": ship.ndr_id, "brand": ship.brand, "item": ship.item_name, "customer": ship.customer_name, "phone": f"•••••••• {ship.phone_last2}",
                     "line1": ship.line1, "landmark": ship.landmark, "city": ship.city, "pincode": ship.pincode, "reason": ship.reason_code, "remark": ship.courier_remark, "attempts": ship.attempt_no,
                     "attempted_at": ship.attempted_at.isoformat() if ship.attempted_at else None, "payment_mode": ship.payment_mode, "amount": ship.cod_amount, "simulated": ship.source == "simulated"},
    }


@router.get("/conversations/{conversation_id}/tms")
async def tms_view(conversation_id: str) -> dict:
    """The TMS's own record, read live. Separate, so a slow TMS never holds up the screen."""
    conv, ship = await _conversation(conversation_id)
    async with db.session() as s:
        tenant = await s.get(Tenant, ship.tenant_id)
    assert tenant
    try:
        r = await runtime.tms(tenant).shipment(ship.awb, timeout=20)
    except (TmsUnavailable, TmsRejected):
        raise HTTPException(503, "The TMS is not responding") from None
    return {"status": r.get("status"), "payment_mode": r.get("payment_mode"), "next_attempt": r.get("next_attempt"), "opted_out": r.get("opted_out"), "timeline": r.get("timeline", [])}


@router.post("/conversations/{conversation_id}/takeover")
async def takeover(conversation_id: str, name: str = Depends(operator)) -> dict:
    """Takes no lock on the chat, so it works even while a reply is being prepared. That reply is then dropped."""
    conv, ship = await _conversation(conversation_id)
    async with db.session() as s:
        changed = await s.scalar(update(Conversation).where(Conversation.id == conv.id, Conversation.bot_paused.is_(False)).values(bot_paused=True, paused_by=name).returning(Conversation.id))
        if changed:
            add_event(s, ship, "takeover", conv, name)
        await s.commit()
    runtime.notify(conv.id)
    return await detail(conversation_id)


@router.post("/conversations/{conversation_id}/handback")
async def handback(conversation_id: str, name: str = Depends(operator)) -> dict:
    conv, ship = await _conversation(conversation_id)
    async with runtime.lock(conv.id), db.session() as s:
        c = await s.get(Conversation, conv.id, with_for_update=True)
        assert c
        if c.bot_paused:
            c.bot_paused, c.paused_by, c.needs_human_reason = False, None, None
            c.slots = {k: v for k, v in c.slots.items() if k not in ("unclear", "bad_pins", "pin_failures")}
            if c.state in ("needs_human", "no_reply"):
                live = await outbox.live_rows(s, ship)
                c.state = "resolved" if any(r.status == "confirmed" for r in live) else "collecting"
            add_event(s, ship, "handback", conv, name)
        await s.commit()
    runtime.notify(conv.id)
    return await detail(conversation_id)


@router.post("/conversations/{conversation_id}/messages")
async def desk_message(conversation_id: str, body: DeskMessage, name: str = Depends(operator)) -> dict:
    conv, ship = await _conversation(conversation_id)
    if not conv.bot_paused:
        raise HTTPException(409, "Take over the chat before you write to the customer")
    if (found := PROMISE.search(body.text)) and not body.confirm:
        raise HTTPException(422, {"kind": "promise", "word": found[0]})
    async with db.session() as s:
        c = await s.get(Conversation, conv.id)
        assert c
        if not await send(s, c, ship, body.text.strip(), sender="ops", actor=name):
            raise HTTPException(409, "This customer opted out, so nothing can be sent")
        await s.commit()
    runtime.notify(conv.id)
    return await detail(conversation_id)


@router.post("/conversations/{conversation_id}/actions")
async def desk_action(conversation_id: str, body: Action, name: str = Depends(operator)) -> dict:
    conv, ship = await _conversation(conversation_id)
    payload: dict
    if body.action == "reattempt":
        if not body.date or not body.slot:
            raise HTTPException(422, "Choose a day and a time")
        if dates.problem(body.date, clock.today_ist()) or body.slot not in dates.open_slots(body.date, clock.now_ist()):
            raise HTTPException(422, "Choose a day from today to 3 days ahead, not a Sunday, and a time that has not started")
        payload = {"date": body.date.isoformat(), "slot": body.slot, "note": "Booked by the NDR desk"}
    elif body.action == "address":
        pin = body.pincode.replace(" ", "")
        if not body.line1.strip() or not body.landmark.strip():
            raise HTTPException(422, "Enter the house number and street, and a landmark")
        if not valid_pincode(pin):
            raise HTTPException(422, "The pincode should have 6 digits")
        async with db.session() as s:
            tenant = await s.get(Tenant, ship.tenant_id)
        assert tenant
        if await service._check_pincode(tenant, pin) is False:
            raise HTTPException(422, "Dellivery does not deliver to that pincode")
        payload = {"line1": body.line1.strip(), "landmark": body.landmark.strip(), "city": body.city.strip() or city_for(pin, ship.city, ship.pincode) or ship.city, "pincode": pin}
    else:
        payload = {"mode": "prepaid"} if body.action == "prepaid" else {"reason": "Return requested through the NDR desk"}
    async with runtime.lock(conv.id):
        async with db.session() as s:
            c = await s.get(Conversation, conv.id, with_for_update=True)
            assert c
            if not c.bot_paused:
                raise HTTPException(409, "Take over the chat first")
            live = await outbox.live_rows(s, ship)
            if body.action in ("address", "prepaid") and any(r.action == "rto" for r in live):
                raise HTTPException(409, "This parcel is already set to return")
            if await outbox.enqueue(s, c, ship, body.action, payload, actor=name) is None:
                raise HTTPException(409, "This parcel already has a recorded booking or return. A second one would double-book the courier, so change it with the TMS team")
            c.proposal = None
            await s.commit()
        await outbox.run_for(conv.id, asyncio.get_running_loop().time() + 15)
    runtime.notify(conv.id)
    return await detail(conversation_id)


@router.post("/shipments/{shipment_id}/start")
async def start_chat(shipment_id: int) -> dict:
    async with runtime.lock(f"ship:{shipment_id}"), db.session() as s:
        ship = await s.get(Shipment, shipment_id)
        if ship is None or ship.source == "simulated":
            raise HTTPException(404, "No such parcel")
        conv = await s.scalar(select(Conversation).where(Conversation.shipment_id == ship.id, Conversation.is_eval.is_(False)).limit(1))
        if conv is None:
            conv = await service.open_rescue(s, ship)
            if conv is None:
                raise HTTPException(409, "This customer opted out")
            await s.commit()
    runtime.notify(conv.id)
    return {"conversation_id": conv.id}


@router.post("/demo")
async def demo(body: Demo) -> dict:
    """Make a test NDR in the TMS sandbox and open its chat."""
    if not get_settings().demo_enabled:
        raise HTTPException(404, "Not found")
    tenant = await poller.demo_tenant()
    if tenant is None:
        raise HTTPException(503, "Set TMS_API_KEY to use the demo")
    try:
        row = await runtime.tms(tenant).create_test_ndr(body.reason, body.language, "Demo Customer")
    except (TmsUnavailable, TmsRejected):
        raise HTTPException(503, "The TMS is not responding. Please try again") from None
    async with db.session() as s:
        ship, _ = await service.save_ndr(s, tenant, row.get("ndr", row), source="sandbox")
        ship.source, ship.preferred_language = "sandbox", body.language
        conv = await service.open_rescue(s, ship)
        assert conv
        await s.commit()
    runtime.notify(conv.id)
    return {"conversation_id": conv.id, "token": conv.token}


@router.get("/metrics")
async def get_metrics() -> dict:
    async with db.session() as s:
        return await metrics(s)


@router.get("/sync")
async def sync_state() -> dict:
    tenant = await poller.demo_tenant()
    if tenant is None:
        return {"state": "no_key"}
    return {**{k: v for k, v in tenant.sync.items() if k != "webhook"}, "state": tenant.sync.get("state", "never"), "not_contacted": await poller.waiting_count(tenant.id), "outreach": get_settings().outreach_enabled}


@router.post("/sync")
async def sync_now() -> dict:
    poller.sync_now.set()
    return await sync_state()


@router.get("/stream")
async def stream(request: Request) -> StreamingResponse:
    """Server-sent events carrying only the id of the chat that changed. The page then fetches it."""
    q: asyncio.Queue[str] = asyncio.Queue()
    runtime.listeners.add(q)

    async def events():
        try:
            yield "retry: 3000\n\n"
            while not runtime.closing:
                try:
                    changed = {await asyncio.wait_for(q.get(), 15)}
                    while not q.empty():
                        changed.add(q.get_nowait())
                    yield f"data: {json.dumps(sorted(changed))}\n\n"
                except TimeoutError:
                    yield ": still here\n\n"
        finally:
            runtime.listeners.discard(q)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

