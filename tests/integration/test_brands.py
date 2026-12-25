"""Per-brand settings."""
import re

from sqlalchemy import select

from app import brands, db
from app.agent.llm import Reading
from app.agent.templates import load, load_formal
from app.brands import Brand
from app.models import Conversation, Message
from app.services import conversation as service
from tests.integration.test_safety import PROMISE


def test_formal_text_matches_the_normal_text_and_promises_nothing():
    for lang, items in load_formal().items():
        for key, text in items.items():
            assert set(re.findall(r"{(\w+)}", text)) == set(re.findall(r"{(\w+)}", load()[lang][key])), key
            assert not PROMISE.search(text), key


async def open_for(stack, brand_name, language="en"):
    row = stack.tms.tenants[stack.key]["ndrs"][0]
    row["brand"], row["customer"]["preferred_language"] = brand_name, language
    async with db.session() as s:
        tenant = await service.get_tenant(s, stack.key, is_eval=False)
        ship, _ = await service.save_ndr(s, tenant, row)
        conv = await service.open_rescue(s, ship)
        await s.commit()
        return conv.id, await s.scalar(select(Message.text).where(Message.conversation_id == conv.id))


async def test_formal_brand_gets_the_formal_opening(stack, monkeypatch):
    monkeypatch.setattr(brands, "_all", lambda: (Brand(), {"Acme": Brand(tone="formal")}))
    assert (await open_for(stack, "Acme"))[1].startswith("Dear customer")


async def test_other_brands_keep_the_normal_opening(stack, monkeypatch):
    monkeypatch.setattr(brands, "_all", lambda: (Brand(), {"Acme": Brand(tone="formal")}))
    assert (await open_for(stack, "Other"))[1].startswith("Hello")


async def test_unsupported_language_falls_back_to_english(stack, monkeypatch):
    monkeypatch.setattr(brands, "_all", lambda: (Brand(), {"Acme": Brand(languages=["en", "hi"])}))
    assert (await open_for(stack, "Acme", "ta"))[1].startswith("Hello")


async def test_an_action_the_brand_does_not_allow_goes_to_the_desk(stack, monkeypatch):
    monkeypatch.setattr(brands, "_all", lambda: (Brand(), {"Acme": Brand(allowed_actions=["reattempt", "address"])}))
    conv_id, _ = await open_for(stack, "Acme")
    await service.receive(conv_id, "I want to pay online", 10)
    async with db.session() as s:
        assert (await s.get(Conversation, conv_id)).needs_human_reason == "Brand does not allow this action"


async def test_llm_opt_out_label_blocks_the_customer(stack):
    chat = await stack.start()
    stack.llm.answers = [Reading(intent="opt_out", date_phrase="none", slot="none", confidence=0.95)]
    assert await chat.say("kindly refrain from this henceforth") == ["You won't receive any more messages from us."]
    assert await chat.say("hello") == [] and chat.shipment["opted_out"] is True
