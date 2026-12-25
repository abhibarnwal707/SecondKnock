import asyncio

import httpx
import pytest

from app.tms.client import TmsClient
from app.tms.errors import TmsNotFound, TmsRejected, TmsUnauthorized, TmsUnavailable
from app.tms.limiter import Limiter
from tests.fake_tms.server import FakeTms, create_fake


class Timer:
    """Virtual time, so a minute of rate limiting takes no real time."""

    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    async def sleep(self, s):
        target = self.t + s
        await asyncio.sleep(0)
        self.t = max(self.t, target)


def setup(count=5, **limits):
    tms = FakeTms(count, rate_limit=limits.pop("server_limit", 10_000))
    key = tms.make_tenant()
    http = httpx.AsyncClient(transport=httpx.ASGITransport(create_fake(tms)))
    client = TmsClient("http://tms", key, Limiter(**({"limit": 10_000, "background": 10_000} | limits)), http, backoff=(0.01,) * 5)
    return tms, key, client


async def test_limiter_never_passes_30_in_any_minute():
    timer = Timer()
    lim = Limiter(clock=timer, sleep=timer.sleep)
    stamps = []

    async def one(i):
        assert await lim.acquire(i % 3 != 0)
        stamps.append(timer())

    await asyncio.gather(*(one(i) for i in range(100)))
    assert len(stamps) == 100
    assert max(sum(1 for s in stamps if t <= s < t + 60) for t in stamps) <= 28


async def test_background_leaves_room_for_customers():
    timer = Timer()
    lim = Limiter(clock=timer, sleep=timer.sleep)
    for _ in range(18):
        assert await lim.acquire(False, deadline=timer() + 1)
    assert not await lim.acquire(False, deadline=timer() + 1)
    for _ in range(10):
        assert await lim.acquire(True, deadline=timer() + 1)
    assert not await lim.acquire(True, deadline=timer() + 1)


async def test_retries_500s_then_succeeds():
    tms, _, c = setup()
    tms.writes_only, tms.fail_next = False, ["500"] * 5
    retries = []
    assert (await c.request("GET", "/v1/ndr", on_retry=retries.append))["total"] == 5
    assert retries == ["error 500"] * 5


async def test_gives_up_with_a_typed_error():
    tms, _, c = setup()
    tms.writes_only, tms.fail_next = False, ["500"] * 9
    with pytest.raises(TmsUnavailable):
        await c.ndr_page(1)


async def test_429_waits_for_retry_after():
    tms, key, c = setup()
    awb = tms.tenants[key]["ndrs"][0]["awb"]
    tms.fail_next = ["429"]
    loop = asyncio.get_running_loop()
    start = loop.time()
    await c.write("opt_out", awb, {}, "k1")
    assert loop.time() - start >= 0.95


async def test_4xx_is_not_retried():
    tms, key, c = setup()
    awb = tms.tenants[key]["ndrs"][0]["awb"]
    with pytest.raises(TmsRejected) as e:
        await c.write("reattempt", awb, {"date": "2020-01-01", "slot": "evening"}, "k")
    assert e.value.code == "BAD_DATE" and len(tms.log) == 1
    with pytest.raises(TmsNotFound):
        await c.ndr_by_awb("NOPE")
    c._auth = {"Authorization": "Bearer bad"}
    with pytest.raises(TmsUnauthorized):
        await c.ndr_page(1)


async def test_lost_response_books_once():
    tms, key, c = setup()
    awb = tms.tenants[key]["ndrs"][0]["awb"]
    today = tms.ist_today()
    from datetime import timedelta
    day = next(d for d in (today + timedelta(days=i) for i in (1, 2)) if d.weekday() != 6)
    tms.fail_next = ["lose", "lose", "500"]
    await c.write("reattempt", awb, {"date": day.isoformat(), "slot": "evening"}, "same-key")
    assert tms.bookings(key, awb) == 1


async def test_all_2000_events_even_when_pages_shift():
    tms, _, c = setup(2000)
    tms.shift_pages = True
    seen = [r["ndr_id"] async for rows, _ in c.all_ndrs() for r in rows]
    assert len(set(seen)) == 2000 and len(seen) == 2001  # the shifted row repeats; upserts absorb it
