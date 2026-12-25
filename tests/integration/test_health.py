import httpx

from app.main import app


async def test_healthz():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://t") as c:
        r = await c.get("/healthz")
        assert r.status_code == 200 and r.json() == {"status": "ok"}
        assert (await c.get("/api/none")).status_code == 404
