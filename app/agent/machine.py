"""The state machine. It decides every action; nothing here talks to the database or sends anything.

`handle` takes what we know plus one message, and returns a Decision for the service layer to apply.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime

from app.agent import address, dates, intents
from app.agent.language import detect
from app.agent.masking import may_send
from app.agent.templates import either, render, say_date, say_slot
from app.agent.text import normalise

Reply = tuple[str, dict]
# After these, only a person may act. After the others the bot can still accept a clear answer.
HARD_REASONS = {"Asked to change a recorded request", "Wrong number", "Customer says they already received it", "Customer says they already paid", "TMS did not accept the request", "TMS is not responding"}
OPENINGS = {"CUSTOMER_NOT_REACHABLE": "open_unreachable", "FUTURE_DELIVERY_REQUESTED": "open_future", "ADDRESS_ISSUE": "open_address", "COD_NOT_READY": "open_cod", "CUSTOMER_REFUSED": "open_refused"}
FIRST_QUESTION = {"CUSTOMER_NOT_REACHABLE": "want", "FUTURE_DELIVERY_REQUESTED": "slot", "ADDRESS_ISSUE": "address", "COD_NOT_READY": "cod", "CUSTOMER_REFUSED": "choice"}
ADDRESS_FIELDS = {"address", "line1", "landmark", "pincode", "city"}
MAX_UNCLEAR = 2
MAX_PIN_FAILURES = 2


@dataclass
class Context:
    reason: str
    language: str
    state: str
    slots: dict
    proposal: dict | None
    now: datetime  # India time
    city: str = ""
    pincode: str = ""
    line1: str = ""
    landmark: str = ""
    done: frozenset[str] = frozenset()  # actions with a live or confirmed write
    booked: tuple[str, str] | None = None  # (date, slot) already confirmed by the TMS
    allowed: frozenset[str] = frozenset({"reattempt", "address", "prepaid", "rto"})
    languages: tuple[str, ...] = ("en", "hinglish", "hi", "ta")
    ops_contact: str = ""
    human_reason: str | None = None
    check_pincode: Callable[[str], Awaitable[bool | None]] | None = None  # None means the TMS did not answer
    read: Callable[[str, str], Awaitable[object | None]] | None = None  # LLM label for (text, question)


@dataclass
class Decision:
    language: str
    state: str
    slots: dict
    proposal: dict | None
    replies: list[Reply] = field(default_factory=list)
    writes: list[tuple[str, dict]] = field(default_factory=list)
    events: list[tuple[str, dict]] = field(default_factory=list)
    human: str | None = None
    opt_out: bool = False


def opening(reason: str, remark: str) -> str:
    if reason == "ADDRESS_ISSUE" and "pincode" in remark.lower():
        return "open_address_pincode"
    return OPENINGS.get(reason, "open_unreachable")


class Turn:
    def __init__(self, ctx: Context, raw: str):
        self.c = ctx
        self.raw = raw
        self.text = normalise(raw)
        self.today = ctx.now.date()
        slots = dict(ctx.slots)
        slots.setdefault("ask", FIRST_QUESTION.get(ctx.reason, "want"))
        self.d = Decision(ctx.language, ctx.state, slots, dict(ctx.proposal) if ctx.proposal else None)
        self.s = slots  # same dict as self.d.slots

    # ---- small helpers -------------------------------------------------
    def say(self, key: str, **params) -> None:
        self.d.replies.append((key, params))

    def event(self, kind: str, **detail) -> None:
        self.d.events.append((kind, detail))

    def ask(self, what: str | None, key: str, **params) -> None:
        if what:
            self.s["ask"] = what
        self.d.state = "collecting"
        self.say(key, **params)

    def to_human(self, reason: str, key: str = "handoff") -> None:
        self.d.human, self.d.state, self.d.proposal = reason, "needs_human", None
        self.say(key)

    def is_other(self, segment: str) -> bool:
        """Parts of an address message that are really about time or something else."""
        sig = intents.scan(segment)
        return bool(dates.parse_when(segment, self.today)) or sig.yes or sig.refuse or sig.prepaid or sig.bargain or sig.abuse

    # ---- questions -----------------------------------------------------
    def repeat_question(self) -> None:
        """Ask the question that is still open."""
        if self.d.proposal:
            self.d.replies.append(self.confirm_reply(self.d.proposal))
            return
        ask = self.s.get("ask")
        if ask == "slot" and self.stored_date():
            self.say("ask_slot_missing", date=self.stored_date(), slots=dates.open_slots(self.stored_date(), self.c.now))
        elif ask in ("want", "slot"):
            self.say("ask_slot")
        elif ask == "day" and self.s.get("slot"):
            self.say("ask_day_missing", slot=self.s["slot"], days=dates.valid_days(self.c.now))
        else:
            self.say({"address": "ask_address", "line1": "ask_line1", "landmark": "ask_landmark", "pincode": "ask_pincode", "city": "ask_city", "choice": "ask_choice", "cod": "ask_cod"}.get(ask, "ask_slot"))

    def stored_date(self) -> date | None:
        value = self.s.get("date")
        d = date.fromisoformat(value) if value else None
        return d if d and not dates.problem(d, self.today) else None

    def confirm_reply(self, p: dict) -> Reply:
        a = set(p["actions"])
        params: dict = {}
        if "address" in a:
            params["address"] = address_line(p)
        if "reattempt" in a:
            params |= {"date": date.fromisoformat(p["date"]), "slot": p["slot"]}
        if a == {"rto"}:
            return "confirm_rto", {}
        base = "address" if "address" in a else "prepaid" if "prepaid" in a else ""
        return {"": "confirm_slot", "address": "confirm_address", "prepaid": "confirm_prepaid"}[base] + ("_slot" if base and "reattempt" in a else ""), params

    # ---- proposing and confirming ---------------------------------------
    def blocked(self, actions: list[str]) -> bool:
        """Stops anything the brand does not allow, or that would write twice."""
        if any(a not in self.c.allowed for a in actions):
            self.to_human("Brand does not allow this action")
            return True
        clash = {"rto": {"rto", "reattempt"}, "reattempt": {"rto", "reattempt"}, "address": {"rto", "address"}, "prepaid": {"rto", "prepaid"}}
        if any(clash[a] & self.c.done for a in actions):
            self.to_human("Asked to change a recorded request", "handoff_change")
            return True
        return False

    def propose(self, actions: list[str], **values) -> None:
        if self.blocked(actions):
            return
        self.d.proposal = {"actions": actions, **values}
        self.d.state = "confirming"
        self.event("proposal_made", actions=actions, **({"date": values["date"], "slot": values["slot"]} if "date" in values else {}))
        self.d.replies.append(self.confirm_reply(self.d.proposal))

    def confirm(self) -> None:
        p = self.d.proposal
        assert p
        if self.blocked(p["actions"]):
            return
        if "reattempt" in p["actions"]:  # the clock may have moved since we asked
            d = date.fromisoformat(p["date"])
            if dates.problem(d, self.today) or p["slot"] not in dates.open_slots(d, self.c.now):
                self.d.proposal = None
                self.schedule(dates.When([d], [p["slot"]]))
                return
        payloads = {
            "address": lambda: {"line1": p["line1"], "landmark": p["landmark"], "city": p["city"], "pincode": p["pincode"]},
            "prepaid": lambda: {"mode": "prepaid"},
            "rto": lambda: {"reason": "Customer confirmed return on chat"},
            "reattempt": lambda: {"date": p["date"], "slot": p["slot"], "note": "Confirmed by customer on chat"},
        }
        self.d.writes = [(a, payloads[a]()) for a in ("address", "prepaid", "rto", "reattempt") if a in p["actions"]]
        self.event("customer_confirmed", actions=p["actions"])
        self.d.proposal, self.d.state = None, "writing"

    # ---- flows ---------------------------------------------------------
    def schedule(self, when: dates.When, extra: list[str] | None = None) -> None:
        """`extra` is another action to confirm together with the slot."""
        now = self.c.now
        stored = self.stored_date()
        if stored and stored in when.excluded:
            self.s.pop("date", None)
            stored = None
        if len(when.slots) == 1:
            self.s["slot"] = when.slots[0]
        elif len(when.slots) > 1:
            self.s.pop("slot", None)
        if len(when.dates) > 1:
            self.s.pop("date", None)
            self.ask("slot", "ask_slot")
            return
        d = when.date or stored
        if when.date:
            if kind := dates.problem(when.date, self.today):
                self.s.pop("date", None)
                options = dates.alternatives(when.date, now)
                slot = self.s.get("slot")
                later = [x for x in options if x > when.date] or options
                if kind == "sunday" and later and slot in dates.open_slots(later[0], now):
                    # Offer one day, so that a plain "yes" is enough to book it.
                    self.say("no_sunday")
                    self.schedule(dates.When([later[0]], [slot]), extra)
                    return
                self.s["offered"] = [x.isoformat() for x in options]
                self.ask("day", "invalid_sunday" if kind == "sunday" else "invalid_range", days=options)
                return
            self.s["date"] = when.date.isoformat()
        self.s.pop("offered", None)
        if d is None:
            if self.s.get("slot"):
                self.ask("day", "ask_day_missing", slot=self.s["slot"], days=dates.valid_days(now))
            else:
                self.ask("slot", "ask_slot")
            return
        free = dates.open_slots(d, now)
        slot = self.s.get("slot") or (free[0] if when.any_time and free else None)
        if slot and slot not in free:
            self.s.pop("slot", None)
            lang = self.d.language
            options = [say_slot(x, lang) for x in free]
            following = next((x for x in dates.valid_days(now) if x > d), None)
            if following:
                options.append(f"{say_date(following, lang)}, {say_slot(slot, lang)}")
            self.s.pop("date", None)
            self.ask("slot", "invalid_slot_today", options=either(options, lang))
            return
        if not slot:
            if not free:
                self.s.pop("date", None)
                self.ask("day", "invalid_range", days=dates.valid_days(now)[:2])
            else:
                self.ask("slot", "ask_slot_missing", date=d, slots=free)
            return
        self.s.update({"date": d.isoformat(), "slot": slot})
        if self.c.booked == (d.isoformat(), slot):  # the same request again gets the same answer
            self.d.state = "resolved"
            self.say("booked", date=d, slot=slot)
            return
        values = {"date": d.isoformat(), "slot": slot}
        if extra and extra != ["reattempt"]:
            values |= {k: self.s[k] for k in ("line1", "landmark", "pincode", "city") if "address" in extra}
            self.propose([*extra, "reattempt"], **values)
        else:
            self.propose(["reattempt"], **values)

    async def collect_address(self, parts: address.Parts) -> None:
        if self.blocked(["address"]):
            return
        s = self.s
        for k in ("line1", "landmark"):
            if v := getattr(parts, k):
                s[k] = address.merge_line1(s.get("line1"), v) if k == "line1" else v
        if parts.city:
            s["said_city"] = parts.city
        extra = dates.parse_when(parts.leftover, self.today) if parts.leftover else dates.When()
        if extra.date and not dates.problem(extra.date, self.today):
            s["date"] = extra.date.isoformat()
        if extra.slot:
            s["slot"] = extra.slot
        if parts.bad_pincode:
            s.pop("pincode", None)
            s["bad_pins"] = s.get("bad_pins", 0) + 1
            self.event("pincode_rejected", why="not 6 digits")
            if s["bad_pins"] > MAX_PIN_FAILURES:
                self.to_human("Pincode rejected more than twice")
            else:
                self.ask("pincode", "bad_pincode")
            return
        if parts.pincode and parts.pincode != s.get("pincode"):
            ok = await self.c.check_pincode(parts.pincode) if self.c.check_pincode else None
            self.event("pincode_checked", pincode=f"ending {parts.pincode[-2:]}", result={True: "served", False: "not served", None: "TMS did not answer"}[ok])
            if ok is False:
                s.pop("pincode", None)
                s["pin_failures"] = s.get("pin_failures", 0) + 1
                if s["pin_failures"] >= MAX_PIN_FAILURES:
                    self.to_human("Pincode not served, twice")
                else:
                    self.ask("pincode", "pincode_not_served")
                return
            s["pincode"] = parts.pincode
        missing = [k for k in ("line1", "landmark", "pincode") if k not in s]
        if missing:
            if len(missing) == 3:
                self.ask("address", "ask_address")
            else:
                self.ask(missing[0], f"ask_{missing[0]}")
            return
        city = address.city_for(s["pincode"], self.c.city, self.c.pincode) or s.get("said_city")
        if not city:
            self.ask("city", "ask_city")
            return
        s["city"] = city
        values = {k: s[k] for k in ("line1", "landmark", "pincode", "city")}
        d, slot = self.stored_date(), s.get("slot")
        if d and slot in dates.open_slots(d, self.c.now) and not self.c.done & {"reattempt", "rto"}:
            self.propose(["address", "reattempt"], **values, date=d.isoformat(), slot=slot)
        else:
            self.propose(["address"], **values)

    def refuse(self) -> None:
        self.propose(["rto"])

    def prepaid(self, when: dates.When) -> None:
        if when.date and when.slot and not self.c.done & {"reattempt", "rto"}:
            self.schedule(when, ["prepaid"])
        else:
            if when.date and not dates.problem(when.date, self.today):
                self.s["date"] = when.date.isoformat()
            if when.slot:
                self.s["slot"] = when.slot
            self.propose(["prepaid"])

    def close_politely(self) -> None:
        self.d.proposal = None
        if self.d.state != "closed_polite":  # one closing line, not an argument
            self.say("close_polite", ops_contact=self.c.ops_contact)
        self.d.state = "closed_polite"

    def steer_back(self) -> None:
        self.say("off_topic")
        if self.d.state in ("resolved", "writing"):
            return
        self.repeat_question()

    def unclear(self) -> None:
        self.s["unclear"] = self.s.get("unclear", 0) + 1
        if self.s["unclear"] >= MAX_UNCLEAR:
            self.to_human("Two messages were not understood")
            return
        self.say("clarify")
        self.repeat_question()

    # ---- main ----------------------------------------------------------
    async def run(self) -> Decision:
        c, t = self.c, self.text
        if intents.is_opt_out(t):
            self.d.opt_out, self.d.proposal, self.d.state = True, None, "opted_out"
            self.say("opted_out")
            return self.d
        if c.state == "needs_human" and c.human_reason in HARD_REASONS:
            return self.d
        if (lang := detect(t)) and lang != self.d.language and (lang in c.languages or self.d.language != "en"):
            self.d.language = lang if lang in c.languages else "en"
            self.event("language_changed", to=self.d.language)
        if c.state == "needs_human":
            self.d.state = "collecting"
        before = self.s.get("unclear", 0)
        await self.route()
        if self.s.get("unclear", 0) == before:
            self.s.pop("unclear", None)
        if c.state == "needs_human" and self.d.state == "collecting" and not self.d.human and self.d.replies and self.d.replies[0][0] == "clarify":
            self.d.state, self.d.replies = "needs_human", []  # a person already has this one
        return self.d

    def parse_address(self) -> address.Parts:
        ask = self.s.get("ask")
        in_address = bool(self.d.proposal and "address" in self.d.proposal["actions"])
        relevant = ask in ADDRESS_FIELDS or in_address or self.c.reason == "ADDRESS_ISSUE" or address.looks_like_address(self.text) or intents.has(address.PIN_WORD + r"\W", self.text)
        if not relevant or self.d.state in ("resolved", "writing") and not address.looks_like_address(self.text):
            return address.Parts()
        expecting = ask if ask in ADDRESS_FIELDS and not self.d.proposal else None
        return address.parse(self.raw, expecting, self.is_other)

    async def route(self) -> None:
        t, sig = self.text, intents.scan(self.text)
        parts = self.parse_address()
        when = dates.parse_when(parts.leftover if parts else t, self.today)
        actionable = bool(when or parts or sig.refuse or sig.prepaid)

        if sig.wrong_number:
            return self.to_human("Wrong number", "wrong_number")
        if sig.received:
            return self.to_human("Customer says they already received it")
        if sig.paid:
            return self.to_human("Customer says they already paid")
        if sig.bargain:
            self.d.proposal = None
            return self.ask("choice", "no_promise") if self.d.state not in ("resolved", "writing") else self.say("no_promise")
        if self.d.proposal:
            return await self.answer_proposal(sig, when, parts)
        if self.d.state in ("resolved", "writing") and not actionable:
            return self.after_done(sig)
        if sig.human and not when and not parts:
            return self.to_human("Customer asked for a person")
        if parts:
            return await self.collect_address(parts)
        if await self.answer_address_question(sig, when):
            return None
        return await self.fresh(sig, when)

    async def answer_address_question(self, sig: intents.Signals, when: dates.When) -> bool:
        """Short answers to "which landmark?" or "which city?"."""
        ask, t = self.s.get("ask"), self.text
        if ask == "landmark" and intents.has(intents.NO_LANDMARK, t):
            self.s["landmark"] = ""
            await self.collect_address(address.Parts())
            return True
        if ask == "city" and not (sig.refuse or sig.yes or sig.abuse) and len(t) <= 40 and not intents.has(r"\d", t):
            name = address._clean(t)
            await self.collect_address(address.Parts(city=address.CITY_NAMES.get(name.lower(), name[:1].upper() + name[1:])))
            return True
        return False

    async def fresh(self, sig: intents.Signals, when: dates.When) -> None:
        """No proposal is open."""
        only_today = not when.slots and all(d == self.today for d in when.dates)
        if sig.off_topic and only_today and not (sig.refuse or sig.prepaid or sig.want):
            return self.steer_back()
        if only_today and "?" in self.text and when.dates and not (sig.want or sig.refuse or sig.prepaid or sig.status):
            return await self.ask_llm(when)  # "today" in a question is often about something else
        if sig.unsure and not when:
            return self.ask("choice", "ask_choice")
        if sig.refuse and not (when.dates and not sig.cancel):
            if sig.want and sig.cancel:
                return self.ask("choice", "ask_choice") if not when else self.schedule(when)
            return self.refuse()
        if sig.prepaid:
            return self.prepaid(when)
        if when or (when.excluded and not sig.abuse):
            return self.schedule(when)
        if sig.address_wrong:
            return self.ask("address", "ask_address") if not self.blocked(["address"]) else None
        if sig.abuse:
            return self.close_politely()
        if sig.keep or sig.want or sig.cash or sig.status:
            return self.next_question()
        if sig.yes:
            return self.plain_yes()
        if sig.no and self.s.get("ask") in ("want", "choice"):
            return self.refuse()
        if sig.no and self.s.get("ask") == "day":
            return self.ask("slot", "ask_slot")
        return await self.ask_llm(when)

    def next_question(self) -> None:
        """They want the parcel, so ask for whatever is missing."""
        if self.c.reason == "ADDRESS_ISSUE" and "address" not in self.c.done:
            return self.ask("address", "ask_address")
        self.schedule(dates.When())

    def plain_yes(self) -> None:
        ask, offered = self.s.get("ask"), self.s.get("offered") or []
        if ask == "day" and len(offered) == 1:
            return self.schedule(dates.When([date.fromisoformat(offered[0])]))
        if ask == "want":
            return self.next_question()
        self.d.state = "collecting"
        self.repeat_question()

    async def answer_proposal(self, sig: intents.Signals, when: dates.When, parts: address.Parts) -> None:
        p = self.d.proposal
        assert p
        actions = p["actions"]
        if sig.human and not when and not parts:
            return self.to_human("Customer asked for a person")
        if actions == ["rto"]:
            if sig.keep or (sig.want and not sig.refuse) or when.dates:
                self.d.proposal = None
                return self.schedule(when)
            if sig.yes or (sig.refuse and not sig.unsure) or intents.starts_with_yes(self.text) and not sig.no:
                return self.confirm()
            if sig.prepaid:
                self.d.proposal = None
                return self.prepaid(when)
            if sig.no:
                self.d.proposal = None
                return self.next_question()
        else:
            if parts:
                changed = {k: v for k, v in parts.values().items() if k != "city" and v != p.get(k)}
                if changed or parts.bad_pincode:
                    if "reattempt" in actions:
                        self.s.update({"date": p["date"], "slot": p["slot"]})
                    self.d.proposal = None
                    self.s.update({k: p[k] for k in ("line1", "landmark", "pincode") if k in p})
                    return await self.collect_address(parts)
                if not sig.no:
                    return self.confirm()
            if sig.refuse and not (when.dates and not sig.cancel):
                self.d.proposal = None
                return self.refuse()
            if sig.cash and "prepaid" in actions and not when:
                self.d.proposal = None
                return self.schedule(when)
            if when or when.excluded:
                return self.edit_slot(p, when, sig)
            if sig.prepaid and "prepaid" not in actions and "address" not in actions:
                self.d.proposal = None
                self.s.update({"date": p["date"], "slot": p["slot"]})
                return self.prepaid(dates.When([date.fromisoformat(p["date"])], [p["slot"]]))
            if sig.yes or (sig.prepaid and "prepaid" in actions) or (intents.starts_with_yes(self.text) and not sig.no and not sig.off_topic and "?" not in self.text):
                return self.confirm()
            if sig.no:
                return self.reject(p)
        if sig.abuse:
            return self.close_politely()
        if sig.off_topic:
            return self.steer_back()
        await self.ask_llm(when)

    def edit_slot(self, p: dict, when: dates.When, sig: intents.Signals) -> None:
        """"Yes, tomorrow evening" agrees. "No, evening instead" edits and asks again."""
        actions = p["actions"]
        others = [a for a in actions if a != "reattempt" and not (a == "prepaid" and sig.cash)]  # "no, I'll pay cash"
        if "reattempt" in actions:
            same_date = not when.dates or [d.isoformat() for d in when.dates] == [p["date"]]
            same_slot = not when.slots or when.slots == [p["slot"]]
            if same_date and same_slot and not when.excluded and not sig.no:
                return self.confirm()
            self.s.update({"date": p["date"], "slot": p["slot"]})
        self.d.proposal = None
        if "address" in others:
            self.s.update({k: p[k] for k in ("line1", "landmark", "pincode", "city")})
        self.schedule(when, others or None)

    def reject(self, p: dict) -> None:
        self.d.proposal = None
        for k in ("date", "slot"):
            self.s.pop(k, None)
        if "address" in p["actions"]:
            for k in ("line1", "landmark", "pincode", "city", "said_city"):
                self.s.pop(k, None)
            return self.ask("address", "ask_address")
        if "prepaid" in p["actions"]:
            return self.ask("cod", "ask_cod")
        self.ask("slot", "ask_slot")

    def after_done(self, sig: intents.Signals) -> None:
        if self.s.get("ask") == "slot" and self.d.state == "resolved" and "reattempt" not in self.c.done and "rto" not in self.c.done:
            # We had offered a slot after fixing the address or payment.
            if sig.human:
                return self.to_human("Customer asked for a person")
            if sig.no:
                self.s["ask"] = "none"
                return self.say("already_done")
            if sig.yes or sig.want or sig.status:
                return self.ask("slot", "ask_slot")
        if sig.human:
            return self.to_human("Customer asked for a person")
        if sig.keep or sig.address_wrong or (sig.want and "rto" in self.c.done):
            return self.to_human("Asked to change a recorded request", "handoff_change")
        if sig.abuse:
            return self.say("close_polite", ops_contact=self.c.ops_contact)
        self.say("off_topic" if sig.off_topic else "recording" if self.d.state == "writing" else "already_done")

    async def ask_llm(self, when: dates.When) -> None:
        """Last resort for wording the rules do not know. The label goes through the same flows as a rule match."""
        stored = " ".join((self.c.line1, self.c.landmark))
        waiting = self.s.get("ask") in ADDRESS_FIELDS or bool(self.d.proposal and "address" in self.d.proposal["actions"])
        if not self.c.read or not may_send(self.raw, stored, waiting):
            return self.unclear()
        question = "Yes or no: confirm the plan?" if self.d.proposal else {"want": "Do you still want it, and when?", "cod": "Pay online, or which day for cash?", "choice": "Deliver again, or return it?"}.get(self.s.get("ask", ""), "Which day and time?")
        r = await self.c.read(self.raw, question)
        if not r or r.confidence < 0.7 or r.intent == "unclear":  # type: ignore[attr-defined]
            return self.unclear()
        self.event("intent_labelled", intent=r.intent)  # type: ignore[attr-defined]
        intent = r.intent  # type: ignore[attr-defined]
        found = dates.parse_when(r.date_phrase, self.today) if r.date_phrase != "none" else dates.When()  # type: ignore[attr-defined]
        if r.slot != "none":  # type: ignore[attr-defined]
            found.slots = [r.slot]  # type: ignore[attr-defined]
        p = self.d.proposal
        if intent == "opt_out":
            self.d.opt_out, self.d.proposal, self.d.state = True, None, "opted_out"
            return self.say("opted_out")
        if p and intent == "confirm":
            return self.confirm()
        if p and intent == "deny":
            return self.reject(p) if p["actions"] != ["rto"] else (setattr(self.d, "proposal", None), self.next_question())[1]
        if intent == "off_topic":
            return self.steer_back()
        if intent == "abuse":
            return self.close_politely()
        if intent == "ask_human":
            return self.to_human("Customer asked for a person")
        if intent == "schedule" and p and found:
            return self.edit_slot(p, found, intents.Signals(no=True))
        self.d.proposal = None
        if intent == "bargain":
            return self.ask("choice", "no_promise")
        if intent == "refuse" or (intent == "deny" and self.s.get("ask") in ("want", "choice")):
            return self.refuse()
        if intent == "prepaid":
            return self.prepaid(found)
        if intent == "address":
            return self.ask("address", "ask_address") if not self.blocked(["address"]) else None
        if intent == "schedule":
            return self.schedule(found)
        if intent in ("want", "confirm"):
            return self.next_question() if intent == "want" else self.plain_yes()
        self.d.proposal = p
        return self.unclear()


def address_line(p: dict) -> str:
    return ", ".join(x for x in (p["line1"], p["landmark"], f"{p['city']} {p['pincode']}") if x)


async def handle(ctx: Context, text: str) -> Decision:
    return await Turn(ctx, text).run()


def text_of(reply: Reply, language: str, tone: str = "friendly") -> str:
    return render(reply[0], language, tone, **reply[1])
