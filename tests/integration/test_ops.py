import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app import clock, db
from app.models import Conversation, Shipment
from app.tms import poller


@pytest.fixture
async def desk(stack, monkeypatch):
    monkeypatch.setattr(stack.settings, "tms_api_key", stack.key)
    r = await stack.api.post("/api/ops/login", json={"name": "Fatima", "password": "test-password"})
    assert r.status_code == 200 and "httponly" in r.headers["set-cookie"].lower() and "samesite=strict" in r.headers["set-cookie"].lower()
    return stack


async def open_demo(stack, reason="CUSTOMER_NOT_REACHABLE", language="en"):
    r = await stack.api.post("/api/ops/demo", json={"reason": reason, "language": language})
    assert r.status_code == 200, r.text
    return r.json()["conversation_id"], r.json()["token"]


async def test_needs_a_password(stack):
    for path in ("queue", "metrics", "me", "sync"):
        assert (await stack.api.get(f"/api/ops/{path}")).status_code == 401
    assert (await stack.api.post("/api/ops/login", json={"name": "x", "password": "no"})).status_code == 401
    stack.api.cookies.set("desk", "Rm9v.99999999999.bad")
    assert (await stack.api.get("/api/ops/me")).status_code == 401


async def test_open_desk_needs_no_password(stack, monkeypatch):
    monkeypatch.setattr(stack.settings, "open_desk", True)
    assert (await stack.api.get("/api/ops/queue")).status_code == 401  # until the page has asked who it is
    assert (await stack.api.get("/api/ops/me")).json() == {"name": "Guest", "open": True}
    assert (await stack.api.get("/api/ops/queue")).status_code == 200


async def test_customer_chat_and_live_queue(desk):
    conv_id, token = await open_demo(desk)
    page = (await desk.api.get(f"/api/chat/{token}")).json()
    assert len(page["messages"]) == 1 and "phone" not in str(page)
    page = (await desk.api.post(f"/api/chat/{token}/messages", json={"text": "tomorrow evening"})).json()
    assert "Shall we come" in page["messages"][-1]["text"]
    q = (await desk.api.get("/api/ops/queue")).json()
    assert q["total"] == 1 and q["rows"][0]["conversation_id"] == conv_id and q["rows"][0]["status"] == "waiting"
    d = (await desk.api.get(f"/api/ops/conversations/{conv_id}")).json()
    assert d["proposal"].startswith("Shall we come") and d["shipment"]["phone"].endswith("99") and "9000099999" not in str(d)
    assert (await desk.api.get("/api/chat/not-a-token")).status_code == 404


async def test_takeover_message_booking_and_handback(desk):
    conv_id, token = await open_demo(desk)
    url = f"/api/ops/conversations/{conv_id}"
    assert (await desk.api.post(url + "/messages", json={"text": "Hi"})).status_code == 409  # not taken over yet
    d = (await desk.api.post(url + "/takeover")).json()
    assert d["paused"] and d["paused_by"] == "Fatima"
    before = len(d["messages"])
    await desk.api.post(f"/api/chat/{token}/messages", json={"text": "tomorrow evening"})
    d = (await desk.api.get(url)).json()
    assert len(d["messages"]) == before + 1  # the bot stayed quiet
    r = await desk.api.post(url + "/messages", json={"text": "I can give you 10% off"})
    assert r.status_code == 422 and r.json()["detail"]["kind"] == "promise"
    assert (await desk.api.post(url + "/messages", json={"text": "Hello, this is Fatima"})).status_code == 200
    book = {"action": "reattempt", "date": "2026-12-24", "slot": "evening"}
    a, b = await asyncio.gather(desk.api.post(url + "/actions", json=book), desk.api.post(url + "/actions", json=book))
    assert sorted([a.status_code, b.status_code]) == [200, 409]
    awb = d["shipment"]["awb"]
    assert desk.tms.bookings(desk.key, awb) == 1
    assert (await desk.api.post(url + "/actions", json={"action": "rto"})).status_code == 409
    d = (await desk.api.post(url + "/handback")).json()
    assert not d["paused"] and d["status"] == "resolved"
    assert {"takeover", "handback"} <= {e["type"] for e in d["events"] if e["actor"] == "Fatima"}
    assert (await desk.api.get(url + "/tms")).json()["status"] == "REATTEMPT_SCHEDULED"


async def test_desk_actions_are_checked(desk):
    conv_id, _ = await open_demo(desk, "ADDRESS_ISSUE")
    url = f"/api/ops/conversations/{conv_id}"
    await desk.api.post(url + "/takeover")
    for bad in ({"action": "reattempt", "date": "2026-12-27", "slot": "evening"}, {"action": "reattempt", "date": "2026-12-23", "slot": "morning"},
                {"action": "address", "line1": "1, X", "landmark": "Y", "pincode": "56003"}, {"action": "address", "line1": "1, X", "landmark": "Y", "pincode": "999999"}):
        assert (await desk.api.post(url + "/actions", json=bad)).status_code == 422, bad
    assert (await desk.api.post(url + "/actions", json={"action": "address", "line1": "1, X", "landmark": "Y", "pincode": "560 038"})).status_code == 200


async def test_metrics_empty_then_counted(desk):
    m = (await desk.api.get("/api/ops/metrics")).json()
    assert m["contacted"] == 0 and m["reply_rate"] is None and m["cost"]["per_rescue"] is None
    _, one = await open_demo(desk)
    await open_demo(desk)
    await desk.start()  # a test-hook chat is not counted
    await desk.api.post(f"/api/chat/{one}/messages", json={"text": "tomorrow evening"})
    desk.forward(minutes=10)
    await desk.api.post(f"/api/chat/{one}/messages", json={"text": "yes"})
    m = (await desk.api.get("/api/ops/metrics")).json()
    assert (m["contacted"], m["replied"], m["rescued"], m["resolved"]) == (2, 1, 1, 1)
    assert m["rescued_rate"] == 50.0 and m["median_from_contact"] == 600
    assert m["cost"]["per_rescue"] == round(4 * 0.115 * 1.18, 2)


async def test_outreach_age_limit_leaves_the_backlog_alone(desk, monkeypatch):
    desk.tms.count = 20
    monkeypatch.setattr(desk.settings, "tms_api_key", desk.tms.make_tenant())
    monkeypatch.setattr(desk.settings, "outreach_max_age_minutes", 60)
    await poller.sync(await poller.demo_tenant())
    async with db.session() as s:
        ships = list(await s.scalars(select(Shipment).order_by(Shipment.id)))
        for i, ship in enumerate(ships):
            ship.attempted_at = clock.now() - timedelta(minutes=5 if i < 3 else 600)
        await s.commit()
    assert await poller.outreach(10) == 3


async def test_sync_reads_everything_once_and_outreach_skips_opt_outs(desk):
    desk.tms.count = 230
    key = desk.tms.make_tenant()
    desk.settings.tms_api_key = key
    tenant = await poller.demo_tenant()
    desk.tms.shift_pages = True
    await poller.sync(tenant)
    assert await poller.sync(tenant) <= 1
    async with db.session() as s:
        assert await s.scalar(select(func.count()).select_from(Shipment)) == 231
    state = (await desk.api.get("/api/ops/sync")).json()
    assert state["state"] == "ok" and state["not_contacted"] == 231
    assert await poller.outreach(10) == 10
    async with db.session() as s:
        started = list(await s.scalars(select(Shipment.attempted_at).join(Conversation)))
        rest = await s.scalar(select(func.max(Shipment.attempted_at)).where(~select(Conversation.id).where(Conversation.shipment_id == Shipment.id).exists()))
    assert min(started) >= rest  # newest failures first


async def test_webhook_is_only_a_hint(desk, monkeypatch):
    monkeypatch.setattr(desk.settings, "webhook_secret", "hook-secret")
    n = desk.tms.add_ndr(desk.key, "COD_NOT_READY", "en", "Late Person")
    assert (await desk.api.post("/webhooks/tms/wrong", json={"awb": n["awb"]})).status_code == 404
    assert (await desk.api.post("/webhooks/tms/hook-secret", json={"event": "ndr.created", "data": {"awb": n["awb"], "brand": "Forged"}})).status_code == 202
    await desk.api.post("/webhooks/tms/hook-secret", json={"awb": "INVENTED"})
    await asyncio.sleep(0.3)
    async with db.session() as s:
        rows = list(await s.scalars(select(Shipment)))
    assert [(r.awb, r.brand) for r in rows] == [(n["awb"], "Wakefit")]


async def test_demo_stop_does_not_silence_the_next_demo(desk):
    _, one = await open_demo(desk)
    await desk.api.post(f"/api/chat/{one}/messages", json={"text": "STOP"})
    _, two = await open_demo(desk)  # same sandbox phone number
    assert len((await desk.api.get(f"/api/chat/{two}")).json()["messages"]) == 1
