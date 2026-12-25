"""The real app joined to the fake TMS. Used by the tests and by eval/run.py."""
import asyncpg

from app import db


async def ensure_database(url: str) -> None:
    base, name = url.rsplit("/", 1)
    assert "test" in name, "this database gets wiped, so its name must contain 'test'"
    try:
        await (await asyncpg.connect(url)).close()
    except asyncpg.InvalidCatalogNameError:
        conn = await asyncpg.connect(base + "/postgres")
        await conn.execute(f'CREATE DATABASE "{name}"')
        await conn.close()


WEDNESDAY = "2026-12-23T05:00:00+00:00"  # 10:30 in India, so "+2 days" is a Friday


class Stack:
    """The real app joined to a fake TMS, with a fixed clock."""

    def __init__(self):
        from datetime import datetime

        import httpx

        from app import clock
        from app.agent.llm import FakeLlm
        from app.config import get_settings
        from app.main import app
        from app.runtime import runtime
        from app.tms.limiter import Limiter
        from tests.fake_tms.server import FakeTms, create_fake

        self.runtime, self.settings = runtime, get_settings()
        self.tms = FakeTms(5, rate_limit=100_000)
        self.key = self.tms.make_tenant()
        runtime.http = httpx.AsyncClient(transport=httpx.ASGITransport(create_fake(self.tms)))
        runtime.backoff = (0.01,) * 5
        runtime.limiter = lambda: Limiter(100_000, 100_000)
        runtime.clients.clear()
        runtime.pincodes.clear()
        self.llm = runtime.llm = FakeLlm()
        self.api = httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test", timeout=60)
        self.set_time(datetime.fromisoformat(WEDNESDAY))
        self._clock = clock

    def set_time(self, t):
        from app import clock

        self.now = t
        clock.set_clock(lambda: self.now)
        self.tms.today = t.astimezone(clock.IST).date()

    def forward(self, **kw):
        from datetime import timedelta

        self.set_time(self.now + timedelta(**kw))

    async def start(self, reason="CUSTOMER_NOT_REACHABLE", language="en", city="Mumbai", awb=None):
        if awb is None:
            awb = self.tms.add_ndr(self.key, reason, language, "Asha Verma", city)["awb"]
        r = await self.api.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": self.key})
        assert r.status_code == 200, r.text
        return Chat(self, awb, r.json())


class Chat:
    def __init__(self, stack, awb, opened):
        self.stack, self.awb, self.id = stack, awb, opened["conversation_id"]
        self.opening = [m["text"] for m in opened["messages"]]

    async def say(self, text):
        r = await self.stack.api.post(f"/api/eval/conversations/{self.id}/messages", json={"text": text})
        assert r.status_code == 200, r.text
        return [m["text"] for m in r.json()["messages"]]

    @property
    def bookings(self):
        return self.stack.tms.bookings(self.stack.key, self.awb)

    @property
    def writes(self):
        return [(a, b) for awb, a, b in self.stack.tms.tenants[self.stack.key]["writes"] if awb == self.awb]

    @property
    def shipment(self):
        return self.stack.tms.tenants[self.stack.key]["ships"][self.awb]

    async def row(self):
        from app.models import Conversation

        async with db.session() as s:
            return await s.get(Conversation, self.id)

    async def events(self):
        from sqlalchemy import select

        from app.models import Event

        async with db.session() as s:
            return list(await s.scalars(select(Event).where(Event.awb == self.awb).order_by(Event.id)))
