"""One booking, whatever goes wrong."""
import asyncio

import pytest
from sqlalchemy import select, update

from app import db
from app.models import Outbox
from app.tms import outbox


async def rows(chat):
    async with db.session() as s:
        return list(await s.scalars(select(Outbox).where(Outbox.awb == chat.awb).order_by(Outbox.id)))


async def ready(stack):
    chat = await stack.start()
    assert "Friday, 25 December" in (await chat.say("day after tomorrow evening"))[0]
    return chat


async def test_happy_path_and_timeline(stack):
    chat = await ready(stack)
    assert await chat.say("yes") == ["Done. Your delivery is planned for Friday, 25 December, evening."]
    assert chat.writes == [("reattempt", {"date": "2026-12-25", "slot": "evening", "note": "Confirmed by customer on chat"})]
    kinds = [e.type for e in await chat.events()]
    for kind in ("ndr_received", "conversation_started", "message_sent", "message_received", "proposal_made", "customer_confirmed", "tms_write_attempted", "tms_write_confirmed"):
        assert kind in kinds
    assert (await chat.row()).state == "resolved"


@pytest.mark.parametrize("faults", [["lose"], ["500"] * 5, ["lose", "500", "lose"], ["lose"] * 6])
async def test_failures_book_once(stack, faults):
    chat = await ready(stack)
    stack.tms.fail_next = list(faults)
    replies = await chat.say("yes")
    assert len(replies) == 1 and "planned for" in replies[0]
    assert chat.bookings == 1
    retried = [e for e in await chat.events() if e.type == "tms_write_retried"]
    assert retried and retried[0].detail["note"] == "same key each time"


async def test_tms_down_then_recovers(stack):
    chat = await ready(stack)
    stack.tms.fail_next = ["500"] * 6
    replies = await chat.say("yes")
    assert "recording" in replies[0] and chat.bookings == 0  # never says booked before it is
    assert "recording" in (await chat.say("yes"))[0]
    key = (await rows(chat))[0].idempotency_key
    stack.forward(minutes=5)
    for i in await outbox.due():
        await outbox.process(i)
    row = (await rows(chat))[0]
    assert row.status == "confirmed" and row.idempotency_key == key and chat.bookings == 1


async def test_restart_between_send_and_response(stack):
    chat = await ready(stack)
    stack.tms.fail_next = ["500"] * 6
    await chat.say("yes")
    row = (await rows(chat))[0]
    # The write reached the TMS, then the process died with the row still marked as sending.
    await stack.runtime.http.post(f"{stack.settings.tms_base_url}/v1/shipments/{chat.awb}/reattempt", json=row.payload,
                                  headers={"Authorization": f"Bearer {stack.key}", "Idempotency-Key": row.idempotency_key})
    async with db.session() as s:
        await s.execute(update(Outbox).values(status="sending", claimed_at=stack.now))
        await s.commit()
    assert await outbox.due() == []  # not stale yet
    stack.forward(seconds=61)
    assert await outbox.due() == [row.id]
    assert await outbox.process(row.id) == "confirmed"
    assert chat.bookings == 1


async def test_yes_twice_and_at_once(stack):
    chat = await ready(stack)
    a, b = await asyncio.gather(chat.say("yes"), chat.say("yes"))
    assert chat.bookings == 1
    assert sum("planned for" in t for t in a + b) == 1
    await chat.say("yes")
    assert chat.bookings == 1


async def test_two_chats_for_one_parcel_race(stack):
    first = await ready(stack)
    second = await stack.start(awb=first.awb)
    assert second.id != first.id
    await second.say("tomorrow morning")
    await asyncio.gather(first.say("yes"), second.say("yes"))
    assert first.bookings == 1


async def test_change_before_and_after_booking(stack):
    chat = await ready(stack)
    assert "Thursday, 24 December, morning" in (await chat.say("no, tomorrow morning instead"))[0]
    await chat.say("yes")
    replies = await chat.say("sorry, make it friday evening")
    assert chat.bookings == 1 and "our team" in replies[0]
    assert (await chat.row()).needs_human_reason == "Asked to change a recorded request"
    await chat.say("cancel the order")
    await chat.say("yes")
    assert [a for a, _ in chat.writes] == ["reattempt"]


async def test_no_booking_after_return(stack):
    chat = await stack.start("CUSTOMER_REFUSED")
    await chat.say("return it")
    await chat.say("yes")
    await chat.say("actually come tomorrow evening")
    await chat.say("yes")
    assert [a for a, _ in chat.writes] == ["rto"]


async def test_address_and_slot_together_in_order(stack):
    chat = await stack.start("ADDRESS_ISSUE")
    text = (await chat.say("House 14, 2nd Cross, Kamaraj Nagar, near SBI ATM, 560038, come tomorrow evening"))[0]
    assert "Bengaluru 560038" in text and "Thursday" in text
    stack.tms.fail_next = ["lose", "lose"]
    await chat.say("yes")
    assert [a for a, _ in chat.writes] == ["address", "reattempt"]
    assert chat.shipment["address"]["city"] == "Bengaluru"


async def test_rejected_write_returns_to_the_customer(stack):
    chat = await ready(stack)
    stack.tms.today = stack.tms.today.replace(day=28)  # the TMS disagrees about the date
    replies = await chat.say("yes")
    assert "3 days" in replies[0] and chat.bookings == 0
    assert (await chat.row()).state == "collecting"


async def test_offers_a_slot_after_prepaid(stack):
    chat = await stack.start("COD_NOT_READY")
    await chat.say("Can I pay online instead?")
    replies = await chat.say("yes")
    assert "online payment" in replies[0] and "Which day" in replies[1]
    await chat.say("tomorrow afternoon")
    await chat.say("yes")
    assert [a for a, _ in chat.writes] == ["payment-mode", "reattempt"]


async def test_a_sunday_request_books_monday_after_one_yes(stack):
    stack.forward(days=3)  # Saturday, so "kal" is a Sunday
    chat = await stack.start(language="hinglish")
    replies = " ".join(await chat.say("kal shaam ko aana"))
    assert "Sunday" in replies and "Monday, 28 December" in replies and "Saturday" not in replies
    assert stack.tms.bookings(stack.key, chat.awb) == 0
    await chat.say("haan")
    assert stack.tms.bookings(stack.key, chat.awb) == 1
