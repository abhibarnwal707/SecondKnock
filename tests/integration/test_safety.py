"""Personal data, promises, STOP and takeover."""
import asyncio
import io
import logging
import re

import httpx
import pytest
from sqlalchemy import select

from app import db
from app.agent.llm import ChatLlm, Reading
from app.agent.masking import mask, may_send
from app.agent.templates import load
from app.logging import RedactingFormatter
from app.models import Conversation, Event, LlmCall, Message, Outbox, Shipment
from app.services import conversation as service
from app.services import reminders
from app.services.send import send

PROMISE = re.compile(r"discount|refund|cash ?back|free|guarantee|coupon|offer|% off|छूट|रिफंड|मुफ़्त|मुफ्त|गारंटी|கூப்பன்|தள்ளுபடி|இலவச|பணம் திரும்ப|உத்தரவாத", re.I)


def test_templates_match_in_every_language_and_promise_nothing():
    all_ = load()
    keys = set(all_["en"])
    for lang, items in all_.items():
        assert set(items) == keys, lang
        for key, text in items.items():
            assert set(re.findall(r"{(\w+)}", text)) == set(re.findall(r"{(\w+)}", all_["en"][key])), (lang, key)
            if key != "no_promise":  # reviewed by hand: it declines, and offers nothing
                assert not PROMISE.search(text), (lang, key)


@pytest.mark.parametrize("prepare", [[], ["tomorrow"], ["tomorrow evening"], ["tomorrow evening", "yes"], ["asdf", "zxcv"], ["you idiots"]])
async def test_stop_in_every_state(stack, prepare):
    chat = await stack.start()
    for t in prepare:
        await chat.say(t)
    assert await chat.say("STOP") == ["You won't receive any more messages from us."]
    for t in ("hello", "STOP", "tomorrow evening", "yes"):
        assert await chat.say(t) == []
    assert chat.shipment["opted_out"] is True
    again = await stack.start(awb=chat.awb)
    assert again.opening == []


async def test_stop_while_the_tms_is_down(stack):
    chat = await stack.start()
    stack.tms.fail_next = ["500"] * 6
    assert len(await chat.say("STOP")) == 1
    assert await chat.say("hello") == []
    async with db.session() as s:
        row = await s.scalar(select(Outbox).where(Outbox.awb == chat.awb))
    assert row.action == "opt_out" and row.status == "unknown"  # the worker keeps trying


async def desk_chat(stack, n=0):
    """A normal chat, not an eval one."""
    async with db.session() as s:
        tenant = await service.get_tenant(s, stack.key, is_eval=False)
        ship, _ = await service.save_ndr(s, tenant, stack.tms.tenants[stack.key]["ndrs"][n])
        ship.preferred_language = "en"
        conv = await service.open_rescue(s, ship)
        await s.commit()
        return conv.id, ship.id


async def test_stop_covers_reminders_desk_messages_and_other_parcels(stack):
    ndrs = stack.tms.tenants[stack.key]["ndrs"]
    ndrs[1]["customer"]["phone"] = ndrs[0]["customer"]["phone"]
    first, _ = await desk_chat(stack, 0)
    second, ship_id = await desk_chat(stack, 1)
    await service.receive(first, "stop", 10)
    stack.forward(hours=2)
    assert await reminders.tick() == (0, 0)
    async with db.session() as s:
        conv, ship = await s.get(Conversation, second), await s.get(Shipment, ship_id)
        assert not await send(s, conv, ship, "Hello from the desk", sender="ops", actor="Fatima")


async def test_one_reminder_then_the_desk(stack):
    conv_id, _ = await desk_chat(stack)
    stack.forward(minutes=59)
    assert await reminders.tick() == (0, 0)
    stack.forward(minutes=2)
    assert await reminders.tick() == (1, 0)
    assert await reminders.tick() == (0, 0)
    stack.forward(minutes=61)
    assert await reminders.tick() == (0, 1)
    stack.forward(hours=9)
    assert await reminders.tick() == (0, 0)
    await service.receive(conv_id, "sorry, tomorrow evening please", 10)
    async with db.session() as s:
        conv = await s.get(Conversation, conv_id)
        assert conv.state == "confirming" and conv.needs_human_reason is None


async def test_a_reply_cancels_the_reminder(stack):
    conv_id, _ = await desk_chat(stack)
    await service.receive(conv_id, "tomorrow evening", 10)
    await service.receive(conv_id, "yes", 10)
    stack.forward(hours=5)
    assert await reminders.tick() == (0, 0)


async def test_takeover_stops_a_reply_being_prepared(stack):
    class SlowLlm:
        async def read(self, *a):
            started.set()
            await release.wait()
            return Reading(intent="schedule", date_phrase="tomorrow", slot="evening", confidence=0.9)

    started, release = asyncio.Event(), asyncio.Event()
    conv_id, _ = await desk_chat(stack)
    stack.runtime.llm = SlowLlm()
    task = asyncio.create_task(service.receive(conv_id, "once the sun has gone down after this one", 10))
    await asyncio.wait_for(started.wait(), 5)
    async with db.session() as s:
        (await s.get(Conversation, conv_id)).bot_paused = True
        await s.commit()
    release.set()
    assert await task == []
    assert await service.receive(conv_id, "tomorrow evening", 10) == []
    assert len(await service.receive(conv_id, "stop", 10)) == 1  # STOP wins over a takeover


async def test_llm_label_goes_through_the_normal_flow(stack):
    chat = await stack.start()
    stack.llm.answers = [Reading(intent="schedule", date_phrase="tomorrow", slot="evening", confidence=0.9)]
    assert "Thursday, 24 December, evening" in (await chat.say("once the sun has gone down after this one"))[0]
    assert chat.writes == []  # a label alone never writes
    await chat.say("yes")
    assert chat.bookings == 1


async def test_low_confidence_asks_again(stack):
    chat = await stack.start()
    stack.llm.answers = [Reading(intent="refuse", date_phrase="none", slot="none", confidence=0.4)]
    assert "did not understand" in (await chat.say("hmm let me see about that"))[0]


@pytest.mark.parametrize("reply", ["timeout", "bad json", "429", "bad label"])
async def test_llm_failures_fall_back_to_rules(stack, reply):
    def handler(request):
        if reply == "timeout":
            raise httpx.ReadTimeout("slow")
        if reply == "429":
            return httpx.Response(429, headers={"retry-after": "30"})
        content = "not json" if reply == "bad json" else '{"intent":"hack","date_phrase":"none","slot":"none","confidence":1}'
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 100, "completion_tokens": 10}})

    calls = []
    transport = httpx.MockTransport(lambda r: (calls.append(1), handler(r))[1])
    stack.runtime.llm = ChatLlm(stack.settings.model_copy(update={"llm_api_key": "test"}), httpx.AsyncClient(transport=transport))
    chat = await stack.start()
    assert "did not understand" in (await chat.say("the moon is made of something"))[0]
    assert len(calls) == 2  # main model once, fallback once
    await chat.say("tomorrow evening")
    await chat.say("yes")
    assert chat.bookings == 1


async def test_llm_daily_cap(stack):
    calls = []
    transport = httpx.MockTransport(lambda r: (calls.append(1), httpx.Response(200, json={"choices": [{"message": {"content": '{"intent":"unclear","date_phrase":"none","slot":"none","confidence":0.9}'}}]}))[1])
    llm = ChatLlm(stack.settings.model_copy(update={"llm_api_key": "test", "llm_daily_cap": 2}), httpx.AsyncClient(transport=transport))
    for _ in range(6):
        await llm.read("x", "q", "r", None)
    assert len(calls) == 4  # two for each model, then none


def test_masking():
    out = mask("I am Asha, call +91 98765 43210 or 98765-43210, mail a.b@x.com, upi asha@okbank, DLVAB12100001, otp 445566 https://x.co/a", "Asha Verma", "DLVAB12100001")
    for secret in ("Asha", "98765", "43210", "a.b@x.com", "okbank", "DLVAB", "445566", "x.co"):
        assert secret not in out, out


def test_address_like_text_is_never_sent():
    for text in ("Flat 302 sector 21", "near the temple", "560038", "५६००३८", "SBI ATM के पास", "கோவில் அருகில்", "I am in Civil Lines now", "it is in Pune"):
        assert not may_send(text, "108, Civil Lines", False), text
    assert not may_send("anything", "", True)
    assert may_send("whenever you like", "108, Civil Lines", False)


async def test_no_personal_data_in_logs_events_or_prompts(stack):
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(RedactingFormatter())
    root = logging.getLogger()
    root.addHandler(handler)
    old = root.level
    root.setLevel(logging.DEBUG)
    try:
        chat = await stack.start("ADDRESS_ISSUE")
        stack.tms.fail_next = ["500", "lose"]
        for t in ("My name is Asha Verma, number 9876501234", "Flat 77, Lotus Residency, near Blue Fountain, 56003", "560038", "yes", "hmm okay then whatever suits Asha"):
            await chat.say(t)
    finally:
        root.removeHandler(handler)
        root.setLevel(old)
    async with db.session() as s:
        events = " ".join(str(e.detail) for e in await s.scalars(select(Event)))
        prompts = " ".join(c.masked_prompt for c in await s.scalars(select(LlmCall)))
        assert await s.scalar(select(Message.id).where(Message.text.contains("Lotus")))  # the desk can still read the chat
        columns = " ".join(str(v) for r in await s.scalars(select(Shipment)) for v in vars(r).values())
    assert "9000099999" not in columns  # the raw phone number is never stored
    seen = buffer.getvalue() + events + prompts + " ".join(stack.llm.prompts)
    assert "tms POST" in seen
    for secret in ("Asha", "Verma", "9876501234", "9000099999", "Lotus", "Residency", "Fountain", "560038", "56003", "Example Lines", stack.key):
        assert secret not in seen, secret


async def test_eval_hook_contract(stack, monkeypatch):
    bad = await stack.api.post("/api/eval/conversations", json={"awb": "X", "tms_api_key": "wrong"})
    assert bad.status_code == 401 and "wrong" not in bad.text
    assert (await stack.api.post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": stack.key})).status_code == 404
    assert (await stack.api.post("/api/eval/conversations/nope/messages", json={"text": "hi"})).status_code == 404
    chat = await stack.start()
    assert (await stack.start(awb=chat.awb)).id == chat.id  # nobody has replied yet
    r = await stack.api.post(f"/api/eval/conversations/{chat.id}/messages", json={"text": "tomorrow evening"})
    assert set(r.json()) == {"messages"} and set(r.json()["messages"][0]) == {"text"}
    monkeypatch.setattr(stack.settings, "eval_hooks_enabled", False)
    assert (await stack.api.post("/api/eval/conversations", json={"awb": "X", "tms_api_key": "y"})).status_code == 404


async def test_languages_follow_the_customer(stack):
    chat = await stack.start(language="hi")
    assert "नमस्ते" in chat.opening[0]
    assert "aayein" in (await chat.say("kal shaam ko aana"))[0]
    assert "ho gayi hai" in (await chat.say("ok"))[0]
    tamil = await stack.start(language=None, city="Chennai")
    assert "வணக்கம்" in tamil.opening[0]
