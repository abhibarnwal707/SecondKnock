"""Reads NDRs from the TMS on a timer. The webhook only makes that faster for one parcel."""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import timedelta

from sqlalchemy import exists, func, select, true

from app import clock, db
from app.config import get_settings
from app.models import Conversation, OptOut, Shipment, Tenant
from app.runtime import runtime
from app.services import conversation as service
from app.tms.errors import TmsNotFound, TmsRejected, TmsUnavailable

log = logging.getLogger("app.poller")
sync_now = asyncio.Event()


async def demo_tenant() -> Tenant | None:
    """The tenant for TMS_API_KEY, or None when no key is set."""
    key = get_settings().tms_api_key
    if not key:
        return None
    async with db.session() as s:
        tenant = await service.get_tenant(s, key, is_eval=False)
        await s.commit()
        return tenant


async def _progress(tenant_id: int, **values) -> None:
    async with db.session() as s:
        t = await s.get(Tenant, tenant_id)
        if t:
            t.sync = {**t.sync, **values}
            await s.commit()


async def sync(tenant: Tenant) -> int:
    """Read every page. Pages can shift while we read, so rows are matched by NDR id. Returns how many were new."""
    await _progress(tenant.id, state="running", started_at=clock.now().isoformat(), read=0)
    read = added = 0
    try:
        async for rows, page in runtime.tms(tenant).all_ndrs():
            async with db.session() as s:
                known = set(await s.scalars(select(Shipment.ndr_id).where(Shipment.tenant_id == tenant.id, Shipment.ndr_id.in_([r["ndr_id"] for r in rows]))))
                for row in rows:
                    if row["ndr_id"] not in known:
                        added += (await service.save_ndr(s, tenant, row))[1]
                await s.commit()
            read += len(rows)
            await _progress(tenant.id, read=read, total=page.get("total"))
        await _progress(tenant.id, state="ok", finished_at=clock.now().isoformat(), added=added)
    except (TmsUnavailable, TmsRejected) as exc:
        log.warning("sync stopped after %d rows: %s", read, exc)
        await _progress(tenant.id, state="failed", error=str(exc)[:100])
    return added


async def hint(awb: str) -> None:
    """A webhook named this AWB. Trust only what the TMS API says about it."""
    tenant = await demo_tenant()
    if tenant is None:
        return
    try:
        row = await runtime.tms(tenant).ndr_by_awb(awb, timeout=120, interactive=False)
    except (TmsNotFound, TmsUnavailable, TmsRejected) as exc:
        log.info("webhook hint ignored: %s", exc)
        return
    async with db.session() as s:
        ship, new = await service.save_ndr(s, tenant, row)
        await s.commit()
    if new:
        log.info("webhook brought a new NDR")


async def outreach(limit: int) -> int:
    """Start chats for the newest failures that have none yet."""
    tenant = await demo_tenant()
    if tenant is None:
        return 0
    started, max_age = 0, get_settings().outreach_max_age_minutes
    recent = Shipment.attempted_at >= clock.now() - timedelta(minutes=max_age) if max_age else true()
    async with db.session() as s:
        ids = list(await s.scalars(select(Shipment.id).where(
            Shipment.tenant_id == tenant.id, Shipment.source == "tms", recent,
            ~exists().where(Conversation.shipment_id == Shipment.id),
            ~exists().where(OptOut.tenant_id == Shipment.tenant_id, OptOut.phone_hash == Shipment.phone_hash, OptOut.scope_awb.in_(["", Shipment.awb])),
        ).order_by(Shipment.attempted_at.desc().nulls_last()).limit(limit)))
        for ship_id in ids:
            ship = await s.get(Shipment, ship_id)
            conv = await service.open_rescue(s, ship) if ship else None
            await s.commit()
            if conv:
                started += 1
                runtime.notify(conv.id)
    return started


async def register_webhook(tenant: Tenant) -> None:
    """Ask the TMS to call us, once per address."""
    public, secret = os.environ.get("PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL"), get_settings().webhook_secret
    if not (public and secret):
        return
    url = f"{public.rstrip('/')}/webhooks/tms/{secret}"
    mark = service.key_hash(url)
    if tenant.sync.get("webhook") == mark:
        return
    try:
        await runtime.tms(tenant).request("POST", "/v1/webhooks", body={"url": url}, interactive=False, timeout=60)
        await _progress(tenant.id, webhook=mark)
    except (TmsUnavailable, TmsRejected) as exc:
        log.warning("webhook not registered: %s", exc)


async def poll_loop() -> None:
    while True:
        try:
            if tenant := await demo_tenant():
                await register_webhook(tenant)
                await sync(tenant)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("poller error")
        sync_now.clear()
        try:
            await asyncio.wait_for(sync_now.wait(), get_settings().poll_interval_seconds)
        except TimeoutError:
            pass


async def outreach_loop() -> None:
    while True:
        try:
            if get_settings().outreach_enabled:
                await outreach(get_settings().outreach_per_minute)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("outreach error")
        await asyncio.sleep(60)


async def lag_seconds() -> float | None:
    tenant = await demo_tenant()
    if tenant is None:
        return None
    done = tenant.sync.get("finished_at")
    return (clock.now() - service._when(done)).total_seconds() if done else None  # type: ignore[operator]


async def waiting_count(tenant_id: int) -> int:
    async with db.session() as s:
        return await s.scalar(select(func.count()).select_from(Shipment).where(
            Shipment.tenant_id == tenant_id, Shipment.source == "tms", ~exists().where(Conversation.shipment_id == Shipment.id))) or 0


