"""TMS client: retries with backoff, rate limiting, pagination and idempotency keys."""
from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import AsyncIterator, Callable
from typing import Any
from urllib.parse import quote

import httpx

from app.tms.errors import TmsNotFound, TmsRejected, TmsUnauthorized, TmsUnavailable
from app.tms.limiter import Limiter

log = logging.getLogger("app.tms")
BACKOFF = (0.5, 1, 2, 4, 8)
WRITE_PATHS = {
    "reattempt": "/v1/shipments/{awb}/reattempt",
    "address": "/v1/shipments/{awb}/address",
    "prepaid": "/v1/shipments/{awb}/payment-mode",
    "rto": "/v1/shipments/{awb}/rto",
    "opt_out": "/v1/shipments/{awb}/opt-out",
}
OnRetry = Callable[[str], None]


class TmsClient:
    def __init__(self, base_url: str, key: str, limiter: Limiter | None = None, http: httpx.AsyncClient | None = None,
                 backoff: tuple[float, ...] = BACKOFF):
        self.limiter = limiter or Limiter()
        self.backoff = backoff
        self.http = http or httpx.AsyncClient(timeout=httpx.Timeout(10, connect=5))
        self.base_url = base_url.rstrip("/")
        self._auth = {"Authorization": f"Bearer {key}"}

    async def request(self, method: str, template: str, *, path: dict[str, str] | None = None, params: dict | None = None,
                      body: dict | None = None, key: str | None = None, interactive: bool = True,
                      timeout: float = 45, on_retry: OnRetry | None = None) -> dict[str, Any]:
        deadline = self.limiter.clock() + timeout
        headers = dict(self._auth)
        if key:
            headers["Idempotency-Key"] = key
        url = self.base_url + template.format(**{k: quote(v, safe="") for k, v in (path or {}).items()})
        failures = throttled = attempt = 0
        reason = "no time left"
        while True:
            if not await self.limiter.acquire(interactive, deadline):
                raise TmsUnavailable("rate limit wait would pass the deadline")
            attempt += 1
            started = time.monotonic()
            remaining = deadline - self.limiter.clock()
            wait: float
            try:
                r = await self.http.request(method, url, params=params, json=body, headers=headers,
                                            timeout=httpx.Timeout(max(0.5, min(10, remaining)), connect=max(0.5, min(5, remaining))))
                status = r.status_code
            except httpx.HTTPError as exc:
                r, status, reason = None, 0, "timeout" if isinstance(exc, httpx.TimeoutException) else "connection lost"
            log.info("tms %s %s status=%s attempt=%d ms=%d", method, template, status or reason, attempt,
                     (time.monotonic() - started) * 1000)

            if r is not None and status < 400:
                try:
                    return r.json()
                except ValueError:
                    reason = "unreadable response"
            elif r is not None and status < 500 and status not in (408, 429):
                raise self._rejection(r)

            if status == 429:
                throttled += 1
                wait = self._retry_after(r) or min(5 * 2 ** (throttled - 1), 60)
                self.limiter.pause(wait)
                reason = "rate limited"
            else:
                if status >= 500 or status == 408:
                    reason = f"error {status}"
                if failures >= len(self.backoff):
                    raise TmsUnavailable(reason)
                wait = self.backoff[failures] * random.uniform(0.75, 1.25)
                failures += 1
            if self.limiter.clock() + wait >= deadline:
                raise TmsUnavailable(reason)
            if on_retry:
                on_retry(reason)
            if status != 429:  # a 429 pause is enforced by the limiter
                await asyncio.sleep(wait)

    @staticmethod
    def _retry_after(r: httpx.Response) -> float | None:
        try:
            return max(0.5, float(r.headers["retry-after"]))
        except (KeyError, ValueError):
            return None

    @staticmethod
    def _rejection(r: httpx.Response) -> TmsRejected:
        try:
            code = str(r.json()["error"]["code"])[:40]
        except Exception:
            code = "UNKNOWN"
        kind = {401: TmsUnauthorized, 403: TmsUnauthorized, 404: TmsNotFound}.get(r.status_code, TmsRejected)
        return kind(r.status_code, code)

    async def ndr_page(self, page: int, *, status: str = "open", interactive: bool = False) -> dict[str, Any]:
        return await self.request("GET", "/v1/ndr", params={"status": status, "page": page, "per_page": 50},
                                  interactive=interactive, timeout=240)

    async def all_ndrs(self, *, status: str = "open") -> AsyncIterator[tuple[list[dict], dict]]:
        page: int | None = 1
        while page:
            data = await self.ndr_page(page, status=status)
            yield data["data"], data
            page = data.get("next_page")

    async def ndr_by_awb(self, awb: str, *, timeout: float = 25, interactive: bool = True) -> dict[str, Any]:
        data = await self.request("GET", "/v1/ndr", params={"awb": awb}, timeout=timeout, interactive=interactive)
        rows = [r for r in data.get("data", []) if r.get("awb") == awb]
        if not rows:
            raise TmsNotFound(404, "NOT_FOUND")
        return max(rows, key=lambda r: r.get("attempted_at") or "")

    async def shipment(self, awb: str, **kw) -> dict[str, Any]:
        return await self.request("GET", "/v1/shipments/{awb}", path={"awb": awb}, **kw)

    async def pincode(self, pincode: str, **kw) -> dict[str, Any]:
        return await self.request("GET", "/v1/pincodes/{pincode}", path={"pincode": pincode}, **kw)

    async def write(self, action: str, awb: str, payload: dict, key: str, **kw) -> dict[str, Any]:
        if not key:
            raise ValueError("a TMS write needs an idempotency key")
        return await self.request("POST", WRITE_PATHS[action], path={"awb": awb}, body=payload, key=key, **kw)

    async def create_test_ndr(self, reason: str, language: str, name: str) -> dict[str, Any]:
        return await self.request("POST", "/v1/sandbox/ndr", body={"reason_code": reason, "language": language, "customer_name": name})
