"""Writes to the TMS, exactly once each.

A row is stored in the same transaction as the customer's "yes". Its idempotency key and payload never change,
so any retry, reconciliation or restart can only repeat the same write.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, timedelta

from sqlalchemy import and_, exists, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app import clock, db
from app.agent import dates
from app.config import get_settings
from app.models import Conversation, OptOut, Outbox, Shipment, Tenant
from app.runtime import runtime
from app.services.send import add_event, send_template
from app.tms.errors import TmsRejected, TmsUnauthorized, TmsUnavailable

log = logging.getLogger("app.outbox")
LIVE = ("pending", "sending", "unknown", "confirmed")
OPEN = ("pending", "sending", "unknown")
STALE_SECONDS = 60
CALL_SECONDS = 40  # shorter than STALE_SECONDS, so a live call is never reclaimed


async def live_rows(session: AsyncSession, ship: Shipment) -> list[Outbox]:
    return list(await session.scalars(select(Outbox).where(
        Outbox.tenant_id == ship.tenant_id, Outbox.ndr_id == ship.ndr_id, Outbox.status.in_(LIVE)).order_by(Outbox.id)))


async def enqueue(session: AsyncSession, conv: Conversation, ship: Shipment, action: str, payload: dict, actor: str = "customer") -> Outbox | None:
    """Add a write, or return None if this parcel already has a live one that it would repeat or contradict."""
    row = await session.scalar(insert(Outbox).values(
        tenant_id=ship.tenant_id, conversation_id=conv.id, ndr_id=ship.ndr_id, awb=ship.awb, action=action, payload=payload)
        .on_conflict_do_nothing().returning(Outbox))
    if row:
        add_event(session, ship, "write_queued", conv, actor, action=action)
    return row


def is_visible(action: str, payload: dict, shipment: dict) -> bool:
    """Does the TMS already show this write?"""
    if action == "reattempt":
        nxt = shipment.get("next_attempt") or {}
        return nxt.get("date") == payload["date"] and nxt.get("slot") == payload["slot"]
    if action == "address":
        now = shipment.get("address") or {}
        return all((now.get(k) or "") == (payload.get(k) or "") for k in ("line1", "landmark", "city", "pincode"))
    if action == "prepaid":
        return str(shipment.get("payment_mode", "")).upper().startswith("PREPAID")
    if action == "rto":
        return shipment.get("status") == "RTO_CONFIRMED"
    return bool(shipment.get("opted_out"))


async def claim(row_id: int) -> Outbox | None:
    """Mark a row as ours and commit before any network call. Earlier writes in the same chat go first."""
    now = clock.now()
    earlier = aliased(Outbox)
    async with db.session() as s:
        row = await s.scalar(update(Outbox).where(
            Outbox.id == row_id,
            or_(Outbox.status.in_(("pending", "unknown")), and_(Outbox.status == "sending", Outbox.claimed_at < now - timedelta(seconds=STALE_SECONDS))),
            ~exists().where(earlier.conversation_id == Outbox.conversation_id, earlier.id < Outbox.id, earlier.status.in_(OPEN)),
        ).values(status="sending", claimed_at=now, attempts=Outbox.attempts + 1).returning(Outbox))
        await s.commit()
        return row


async def process(row_id: int, *, timeout: float = CALL_SECONDS, lock_held: bool = False) -> str | None:
    """Send one row. Returns its new status, or None if someone else has it."""
    row = await claim(row_id)
    if row is None:
        return None
    async with db.session() as s:
        tenant = await s.get(Tenant, row.tenant_id)
    assert tenant
    client = runtime.tms(tenant)
    retries: list[str] = []
    status, code, via = "unknown", None, "response"
    try:
        await client.write(row.action, row.awb, row.payload, row.idempotency_key, timeout=min(timeout, CALL_SECONDS), on_retry=retries.append)
        status = "confirmed"
    except TmsRejected as exc:
        status, code = "rejected", "UNAUTHORIZED" if isinstance(exc, TmsUnauthorized) else exc.code
    except TmsUnavailable as exc:
        code = str(exc)
        try:  # the write may have been saved, so look
            if is_visible(row.action, row.payload, await client.shipment(row.awb, timeout=min(8, max(1, timeout / 3)))):
                status, via = "confirmed", "read-back"
        except (TmsUnavailable, TmsRejected):
            pass
    if lock_held or not row.conversation_id:
        return await _finish(row, status, code, retries, via)
    async with runtime.lock(row.conversation_id):
        return await _finish(row, status, code, retries, via)


async def _finish(claimed: Outbox, status: str, code: str | None, retries: list[str], via: str) -> str | None:
    """Record the result and tell the customer, in one transaction, so there is one "booked" message."""
    async with db.session() as s:
        row = await s.scalar(select(Outbox).where(Outbox.id == claimed.id).with_for_update())
        if row is None or row.status != "sending" or row.claimed_at != claimed.claimed_at:
            return None
        conv = await s.scalar(select(Conversation).where(Conversation.id == row.conversation_id).with_for_update())
        ship = await s.scalar(select(Shipment).where(Shipment.tenant_id == row.tenant_id, Shipment.ndr_id == row.ndr_id))
        assert conv and ship
        row.status, row.last_error = status, code
        add_event(s, ship, "tms_write_attempted", conv, action=row.action, attempt=row.attempts)
        if retries:
            add_event(s, ship, "tms_write_retried", conv, action=row.action, times=len(retries), reasons=sorted(set(retries)), note="same key each time")
        if status == "confirmed":
            row.confirmed_at = clock.now()
            add_event(s, ship, "tms_write_confirmed", conv, action=row.action, via=via)
            await _confirmed(s, row, conv, ship)
        elif status == "rejected":
            add_event(s, ship, "tms_write_rejected", conv, action=row.action, code=code)
            await _rejected(s, row, conv, ship, code or "")
        else:
            row.next_attempt_at = clock.now() + timedelta(seconds=min(300, 5 * 2 ** min(row.attempts, 6)))
            add_event(s, ship, "tms_write_failed", conv, action=row.action, reason=code, note="will retry with the same key")
            if row.attempts >= get_settings().outbox_max_attempts and conv.needs_human_reason is None:
                conv.needs_human_reason = "TMS is not responding"
                add_event(s, ship, "handoff", conv, reason=conv.needs_human_reason)
        await s.commit()
        runtime.notify(conv.id)
        return status


async def _confirmed(s: AsyncSession, row: Outbox, conv: Conversation, ship: Shipment) -> None:
    if row.action == "opt_out":
        await s.execute(update(OptOut).where(OptOut.tenant_id == ship.tenant_id, OptOut.phone_hash == ship.phone_hash, OptOut.scope_awb.in_(["", ship.awb])).values(tms_synced=True))
        return
    p = row.payload
    if row.action == "address":
        ship.line1, ship.landmark, ship.city, ship.pincode = p["line1"], p["landmark"], p["city"], p["pincode"]
    elif row.action == "prepaid":
        ship.payment_mode = "PREPAID_PENDING"
    others = [r for r in await live_rows(s, ship) if r.id != row.id and r.action != "opt_out"]
    waiting = [r for r in others if r.status in OPEN and r.conversation_id == conv.id]
    if conv.state != "opted_out":
        conv.resolved_at = conv.resolved_at or clock.now()
        conv.outcome = conv.outcome or row.action
        if conv.needs_human_reason == "TMS is not responding":
            conv.needs_human_reason = None
        if not waiting and not conv.needs_human_reason:
            conv.state = "resolved"
    if row.action == "reattempt":
        await send_template(s, conv, ship, "booked", date=date.fromisoformat(p["date"]), slot=p["slot"])
        return
    await send_template(s, conv, ship, {"address": "address_updated", "prepaid": "prepaid_done", "rto": "rto_done"}[row.action])
    # The TMS leaves the parcel with no next attempt after these two, so offer a slot.
    if row.action in ("address", "prepaid") and not any(r.action in ("reattempt", "rto") for r in others) and conv.state == "resolved":
        conv.slots = {k: v for k, v in conv.slots.items() if k in ("date", "slot")} | {"ask": "slot"}
        await send_template(s, conv, ship, "ask_slot")


async def _rejected(s: AsyncSession, row: Outbox, conv: Conversation, ship: Shipment, code: str) -> None:
    """Nothing was written. Go back to the customer when they can fix it, otherwise to the desk."""
    slots = dict(conv.slots)
    followers = await s.scalars(select(Outbox).where(Outbox.conversation_id == conv.id, Outbox.id > row.id, Outbox.status == "pending", Outbox.action == "reattempt"))
    if row.action == "address":
        for f in followers:
            f.status, f.last_error = "cancelled", "address was not accepted"
            slots.update(date=f.payload["date"], slot=f.payload["slot"])
    if row.action == "opt_out":  # still blocked on our side
        conv.needs_human_reason = "TMS did not accept the opt-out"
        return
    if code == "OPTED_OUT":
        await add_opt_out(s, conv, ship, synced=True)
        conv.state = "opted_out"
        return
    if code == "NOT_SERVICEABLE":
        slots.pop("pincode", None)
        conv.state, conv.slots = "collecting", slots | {"ask": "pincode"}
        await send_template(s, conv, ship, "pincode_not_served")
    elif code in ("SUNDAY", "BAD_DATE", "BAD_SLOT"):
        slots.pop("date", None)
        conv.state, conv.slots = "collecting", slots | {"ask": "day"}
        await send_template(s, conv, ship, "invalid_sunday" if code == "SUNDAY" else "invalid_range", days=dates.valid_days(clock.now_ist())[:2])
    else:
        conv.state, conv.needs_human_reason = "needs_human", "TMS did not accept the request"
        add_event(s, ship, "handoff", conv, reason=conv.needs_human_reason)
        await send_template(s, conv, ship, "handoff")


async def add_opt_out(s: AsyncSession, conv: Conversation, ship: Shipment, synced: bool = False) -> None:
    # Every sandbox test parcel shares one phone number, so there the block covers phone and AWB together.
    scope = ship.awb if conv.is_eval or ship.source == "sandbox" else ""
    await s.execute(insert(OptOut).values(tenant_id=ship.tenant_id, phone_hash=ship.phone_hash, scope_awb=scope, tms_synced=synced).on_conflict_do_nothing())


async def run_for(conversation_id: str, deadline: float) -> bool:
    """Run a chat's open writes now, in order. The caller holds the chat's lock. True when none are left."""
    loop = asyncio.get_running_loop()
    while True:
        async with db.session() as s:
            row_id = await s.scalar(select(Outbox.id).where(Outbox.conversation_id == conversation_id, Outbox.status == "pending").order_by(Outbox.id).limit(1))
            still_open = await s.scalar(select(exists().where(Outbox.conversation_id == conversation_id, Outbox.status.in_(OPEN))))
        if row_id is None:
            return not still_open
        left = deadline - loop.time()
        if left <= 0.5 or await process(row_id, timeout=left, lock_held=True) in (None, "unknown"):
            runtime.wake.set()
            return False


async def due(limit: int = 10) -> list[int]:
    now = clock.now()
    earlier = aliased(Outbox)
    async with db.session() as s:
        return list(await s.scalars(select(Outbox.id).where(
            or_(and_(Outbox.status.in_(("pending", "unknown")), Outbox.next_attempt_at <= now),
                and_(Outbox.status == "sending", Outbox.claimed_at < now - timedelta(seconds=STALE_SECONDS))),
            ~exists().where(earlier.conversation_id == Outbox.conversation_id, earlier.id < Outbox.id, earlier.status.in_(OPEN)),
        ).order_by(Outbox.next_attempt_at).limit(limit)))


async def worker() -> None:
    """Finishes writes that were not completed inline, including any left behind by a restart."""
    while True:
        try:
            ids = await due()
            if ids:
                await asyncio.gather(*(process(i) for i in ids), return_exceptions=False)
                continue
            runtime.wake.clear()
            try:
                await asyncio.wait_for(runtime.wake.wait(), 5)
            except TimeoutError:
                pass
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("outbox worker error")
            await asyncio.sleep(5)
