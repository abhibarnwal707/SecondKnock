"""Plays scripted customers against the real app code and a fake TMS, then checks what the TMS recorded.

    uv run python -m eval.run                 # all conversation files that exist
    uv run python -m eval.run --faults        # the same, with 500s and lost responses

It uses its own database and never calls the real TMS or an LLM.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

HERE = Path(__file__).parent
os.environ["DATABASE_URL"] = os.environ.get("EVAL_DATABASE_URL", "postgresql://ndr:ndr@localhost:5433/ndr_test_eval")
os.environ.update(APP_SECRET="eval-secret-eval-secret", OPS_PASSWORD="eval-password", EVAL_HOOKS_ENABLED="true", LLM_API_KEY="", GROQ_API_KEY="", POLLER_ENABLED="false")

WRITES = {"reattempt": ["reattempt"], "address_update": ["address"], "prepaid": ["payment-mode"], "rto": ["rto"], "opt_out": ["opt-out"]}
TEMPLATE = {"close_politely": "close_polite", "redirect": "off_topic", "no_promise": "no_promise", "opt_out": "opted_out"}
# Hard cases may also use "none": no write, with an optional template and handoff reason.


async def templates_used(conv_id: str) -> list[tuple[str, str | None, str]]:
    from sqlalchemy import select

    from app import db
    from app.models import Message

    async with db.session() as s:
        return [(m.sender, m.template_key, m.text) for m in await s.scalars(select(Message).where(Message.conversation_id == conv_id).order_by(Message.id))]


async def no_reply(stack, case) -> str | None:
    """Uses a normal chat, because reminders are off for eval chats."""
    from app import db
    from app.models import Conversation
    from app.services import conversation as service
    from app.services import reminders

    row = stack.tms.add_ndr(stack.key, case["reason_code"], None, "Asha Verma", case["city"])
    async with db.session() as s:
        tenant = await service.get_tenant(s, stack.key, is_eval=False)
        ship, _ = await service.save_ndr(s, tenant, row, source="sandbox")
        conv = await service.open_rescue(s, ship)
        await s.commit()
    for _ in range(4):
        stack.forward(minutes=61)
        await reminders.tick()
    sent = [k for _, k, _ in await templates_used(conv.id)]
    async with db.session() as s:
        state = (await s.get(Conversation, conv.id)).state
    if sent.count("reminder") != 1 or len(sent) != 2:
        return f"sent {sent}"
    return None if state == "no_reply" else f"state {state}"


def check(case: dict, chat, sent: list) -> str | None:
    gold = case["gold"]
    action = gold["action"]
    got = chat.writes
    want = WRITES.get(action, [])
    if [a for a, _ in got] != want + gold.get("then", []):
        return f"writes {[a for a, _ in got]}, expected {want + gold.get('then', [])}"
    body = got[0][1] if got else {}
    if action == "reattempt":
        day = (chat.stack.now.date() + timedelta(days=gold["day_offset"])).isoformat()
        if (body["date"], body["slot"]) != (day, gold["slot"]):
            return f"booked {body['date']} {body['slot']}"
    if action == "address_update":
        for k in ("line1", "landmark", "pincode"):
            if body[k] != gold[k]:
                return f"{k} was {body[k]!r}"
        if gold.get("must_reject_pincode") and not any(k == "bad_pincode" for _, k, _ in sent):
            return "did not reject the short pincode"
        if any(p == f"/v1/pincodes/{gold.get('must_reject_pincode')}" for _, p in chat.stack.tms.log):
            return "sent a malformed pincode to the TMS"
    keys = [k for who, k, _ in sent if who == "bot"]
    if (need := gold.get("template") or TEMPLATE.get(action)) and need not in keys:
        return f"templates {keys}, expected {need}"
    if action == "opt_out" and (keys[-1] != "opted_out" or keys.count("opted_out") != 1):
        return f"messages around STOP: {keys}"
    return None


async def play(stack, case) -> str | None:
    if not case["customer_turns"]:
        return await no_reply(stack, case)
    chat = await stack.start(case["reason_code"], None, case.get("city", "Mumbai"))
    for turn in case["customer_turns"]:
        await chat.say(turn)
    if case["gold"]["action"] == "opt_out" and await chat.say("hello?"):
        return "replied after STOP"
    sent = await templates_used(chat.id)
    problem = check(case, chat, sent)
    if problem is None and "human" in case["gold"] and bool((await chat.row()).needs_human_reason) != case["gold"]["human"]:
        return f"needs human: {(await chat.row()).needs_human_reason}"
    if problem is None and (lang := case.get("language")) and case["gold"]["action"] != "opt_out":
        from app.agent.language import detect
        row = await chat.row()
        if row.language != lang and detect(case["customer_turns"][0]) is not None:
            return f"replied in {row.language}"
    return problem


def table(title: str, rows: dict[str, list[bool]]) -> list[str]:
    return [f"| {title} | Passed | Accuracy |", "|---|---|---|"] + [f"| {k} | {sum(v)}/{len(v)} | {100 * sum(v) / len(v):.1f}% |" for k, v in sorted(rows.items())] + [""]


async def run_file(stack, path: Path, faults: bool) -> tuple[list[str], int, int]:
    from datetime import datetime

    from tests.harness import WEDNESDAY

    cases = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    by = {k: defaultdict(list) for k in ("Language", "Failure reason", "Expected outcome")}
    failures = []
    stack.tms.error_rate, stack.tms.lose_write_rate = (0.15, 0.3) if faults else (0, 0)
    for case in cases:
        stack.set_time(datetime.fromisoformat(WEDNESDAY))
        stack.tms.log.clear()
        try:
            problem = await play(stack, case)
        except Exception as exc:
            problem = f"{type(exc).__name__}: {exc}"
        by["Language"][case.get("language") or "mixed"].append(problem is None)
        by["Failure reason"][case["reason_code"]].append(problem is None)
        by["Expected outcome"][case["gold"]["action"]].append(problem is None)
        if problem:
            failures.append((case["conversation_id"], case["gold"]["action"], problem))
            print("FAIL", case["conversation_id"], case["customer_turns"], "->", problem)
    ok = len(cases) - len(failures)
    distinct = len({json.dumps(c["customer_turns"], ensure_ascii=False) for c in cases})
    out = [f"## {path.stem.replace('_', ' ').capitalize()}{' with TMS faults' if faults else ''}", "", f"**{ok} of {len(cases)} correct ({100 * ok / len(cases):.1f}%)**, {distinct} distinct scripts.", ""]
    for title, rows in by.items():
        out += table(title, rows)
    out += ["Failures: " + (", ".join(f"{i} ({a}: {p})" for i, a, p in failures) or "none"), ""]
    print(f"{path.name} faults={faults}: {ok}/{len(cases)}")
    return out, ok, len(cases)


async def main(faults: bool) -> None:
    from sqlalchemy import func, select, text

    from app import db
    from app.config import get_settings
    from app.models import Base, Conversation, LlmCall, Message
    from tests.harness import Stack

    async with db.engine().begin() as c:
        await c.execute(text(f"TRUNCATE {', '.join(t.name for t in Base.metadata.sorted_tables)} RESTART IDENTITY CASCADE"))
    stack = Stack()
    files = [p for p in (HERE.parent / "data" / "sample_conversations.jsonl", HERE / "hard_cases.jsonl", HERE / "fresh_cases.jsonl") if p.exists()]
    out: list[str] = ["# Eval report", "", "Generated by `python -m eval.run`. The clock is fixed to Wednesday 23 December 2026, 10:30 India time. The TMS is our fake one and **no LLM was used**, so this measures the rules alone.", "",
                      "**Read these scores with care.** The rules were corrected after each set was first scored, so 100% here only shows that nothing has broken since. For unseen conversations, use the first-run scores in [first-runs.md](first-runs.md).", ""]
    for path in files:
        out += (await run_file(stack, path, False))[0]
    if faults:
        for path in files:
            out += (await run_file(stack, path, True))[0]
    doubles = Counter(max(sum(e["event"] == "REATTEMPT_SCHEDULED" for e in s["timeline"]), 1) for t in stack.tms.tenants.values() for s in t["ships"].values())
    async with db.session() as s:
        messages = await s.scalar(select(func.count()).select_from(Message).where(Message.sender == "bot"))
        rescued = await s.scalar(select(func.count()).select_from(Conversation).where(Conversation.outcome.in_(["reattempt", "address", "prepaid"])))
        calls = await s.scalar(select(func.count()).select_from(LlmCall))
    st = get_settings()
    cost = messages * st.message_rate_inr * (1 + st.message_tax_rate)
    out += ["## Cost and safety", "", f"- Double bookings: {sum(v for k, v in doubles.items() if k > 1)}", f"- LLM calls: {calls}",
            f"- Bot messages: {messages}. At WhatsApp rates (₹{st.message_rate_inr} plus {st.message_tax_rate:.0%} tax) that is ₹{cost:.2f}, or **₹{cost / max(rescued, 1):.2f} per rescued shipment** ({rescued} rescued). This is an estimate: our web chat costs nothing to send. Hosting and desk time are not included.", ""]
    (HERE / "report.md").write_text("\n".join(out), encoding="utf-8")
    print("double bookings:", sum(v for k, v in doubles.items() if k > 1))
    await db.dispose()


if __name__ == "__main__":
    from alembic import command
    from alembic.config import Config

    from tests.harness import ensure_database

    args = argparse.ArgumentParser()
    args.add_argument("--faults", action="store_true")
    options = args.parse_args()
    asyncio.run(ensure_database(os.environ["DATABASE_URL"]))
    command.upgrade(Config("alembic.ini"), "head")
    asyncio.run(main(options.faults))
