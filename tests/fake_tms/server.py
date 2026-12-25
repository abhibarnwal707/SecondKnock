"""A stand-in for the TMS sandbox, matching docs/tms-findings.md, with switches for every failure.

Run alone:  uvicorn tests.fake_tms.server:app --port 9000
All names, phone numbers and addresses here are invented.
"""
from __future__ import annotations

import asyncio
import copy
import random
import re
import time
import uuid
from collections import defaultdict, deque
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

IST = ZoneInfo("Asia/Kolkata")
CITIES = {"Mumbai": ("400", "hi"), "Delhi": ("110", "hi"), "Bengaluru": ("560", "en"), "Jaipur": ("302", "hi"),
          "Pune": ("411", "en"), "Coimbatore": ("641", "ta"), "Lucknow": ("226", "hi"), "Hyderabad": ("500", "en"),
          "Chennai": ("600", "ta"), "Patna": ("800", "hi")}
REASONS = {
    "CUSTOMER_NOT_REACHABLE": ["Phone switched off, no answer at door"],
    "FUTURE_DELIVERY_REQUESTED": ["Customer asked to come later"],
    "ADDRESS_ISSUE": ["Address incomplete, house number missing", "Could not locate, landmark needed", "Pincode mismatch"],
    "COD_NOT_READY": ["Customer did not have cash"],
    "CUSTOMER_REFUSED": ["Refused at door", "Customer says not ordered"],
}
BRANDS = ["Wakefit", "Plum", "boAt", "Sugar Cosmetics", "Mamaearth", "Bewakoof", "Lenskart Lite", "Snitch"]
FIRST = ["Tara", "Nikhil", "Meena", "Farhan", "Divya", "Rohit", "Selvi", "Imran"]
LAST = ["Example", "Sample", "Demo", "Testwala"]
ITEMS = ["Kurta", "Trimmer", "Pillow", "Face wash", "Sunglasses", "Backpack"]


class FakeTms:
    def __init__(self, count: int = 120, rate_limit: int = 30):
        self.count, self.rate_limit = count, rate_limit
        self.error_rate = 0.0
        self.lose_write_rate = 0.0
        self.fail_next: list[str] = []  # any of: "500", "lose", "429", "slow"
        self.writes_only = True  # fail_next applies to writes only
        self.delay = 0.0
        self.shift_pages = False
        self.today: date | None = None
        self.open_access = False  # accept any key, for local demos
        self.tenants: dict[str, dict] = {}
        self.calls: dict[str, deque] = defaultdict(deque)
        self.log: list[tuple[str, str]] = []
        self.max_in_window = 0
        self.rng = random.Random(7)

    def ist_today(self) -> date:
        return self.today or datetime.now(IST).date()

    def make_tenant(self, key: str | None = None) -> str:
        key = key or "fake_" + uuid.uuid4().hex
        rng, prefix = random.Random(11), uuid.uuid4().hex[:4].upper()
        ndrs, ships = [], {}
        now = datetime.now(UTC)
        for i in range(self.count):
            city = rng.choice(list(CITIES))
            pin, lang = CITIES[city]
            reason = rng.choices(list(REASONS), [38, 14, 23, 12, 13])[0]
            n = {"ndr_id": f"NDR{prefix}{i:05d}", "awb": f"DLV{prefix}{100000 + i}", "brand": rng.choice(BRANDS), "reason_code": reason,
                 "courier_remark": rng.choice(REASONS[reason]), "attempt_no": rng.choice([1, 2]),
                 "attempted_at": (now - timedelta(minutes=rng.randint(5, 4000))).isoformat().replace("+00:00", "Z"),
                 "payment_mode": "COD", "cod_amount": rng.choice([199, 399, 549, 749, 899, 999, 1299, 1649]),
                 "customer": {"name": f"{rng.choice(FIRST)} {rng.choice(LAST)}", "phone": f"90000{i:05d}", "preferred_language": rng.choice([lang, lang, None])},
                 "address": {"line1": f"{rng.randint(1, 400)}, Example Street", "city": city, "pincode": f"{pin}0{rng.randint(10, 60)}"},
                 "items": [{"sku": f"SKU{i}", "name": rng.choice(ITEMS), "qty": 1}]}
            ndrs.append(n)
            ships[n["awb"]] = self._ship(n)
        self.tenants[key] = {"ndrs": ndrs, "ships": ships, "idem": {}, "hooks": [], "writes": []}
        return key

    @staticmethod
    def _ship(n: dict) -> dict:
        return {"awb": n["awb"], "brand": n["brand"], "status": "NDR", "payment_mode": "COD", "cod_amount": n["cod_amount"],
                "address": dict(n["address"]), "next_attempt": None, "opted_out": False,
                "timeline": [{"at": n["attempted_at"], "event": "DELIVERY_FAILED", "detail": n["reason_code"]}]}

    def add_ndr(self, key: str, reason: str, language: str | None, name: str, city: str = "Mumbai") -> dict:
        t, uid = self.tenants[key], uuid.uuid4().hex[:8].upper()
        n = {"ndr_id": f"NDRS{uid}", "awb": f"DLVS{uid}", "brand": "Wakefit", "reason_code": reason,
             "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2,
             "attempted_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"), "payment_mode": "COD", "cod_amount": 399,
             "customer": {"name": name, "phone": "9000099999", "preferred_language": language},
             "address": {"line1": "12, Example Lines", "city": city, "pincode": CITIES[city][0] + "013"},
             "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}]}
        t["ndrs"].insert(0, n)
        t["ships"][n["awb"]] = self._ship(n)
        return n

    def events(self, key: str, awb: str, name: str) -> list[dict]:
        return [e for e in self.tenants[key]["ships"][awb]["timeline"] if e["event"] == name]

    def bookings(self, key: str, awb: str) -> int:
        return len(self.events(key, awb, "REATTEMPT_SCHEDULED"))


def error(status: int, code: str, message: str, headers=None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status, headers=headers)


def create_fake(tms: FakeTms) -> FastAPI:
    app = FastAPI()
    app.state.tms = tms

    @app.middleware("http")
    async def gate(request: Request, call_next):
        path = request.url.path
        if path in ("/", "/v1/sandbox/tenants", "/healthz"):
            return await call_next(request)
        key = request.headers.get("authorization", "").removeprefix("Bearer ")
        if key not in tms.tenants:
            if not (tms.open_access and key):
                return error(401, "UNAUTHORIZED", "Missing or invalid API key")
            tms.make_tenant(key)
        request.state.key = key
        q, now = tms.calls[key], time.monotonic()
        while q and now - q[0] >= 60:
            q.popleft()
        if len(q) >= tms.rate_limit:
            return error(429, "RATE_LIMITED", "Too many requests", {"Retry-After": str(int(60 - (now - q[0])) + 1)})
        q.append(now)
        tms.max_in_window = max(tms.max_in_window, len(q))
        tms.log.append((request.method, path))
        write = request.method == "POST" and path.startswith("/v1/shipments")
        fault = tms.fail_next.pop(0) if tms.fail_next and (write or not tms.writes_only) else ""
        if tms.delay or fault == "slow":
            await asyncio.sleep(tms.delay or 1)
        if fault == "429":
            return error(429, "RATE_LIMITED", "Too many requests", {"Retry-After": "1"})
        if fault == "500" or (not fault and tms.rng.random() < tms.error_rate):
            return error(500, "INTERNAL", "Something went wrong")
        response = await call_next(request)
        if fault == "lose" or (write and tms.rng.random() < tms.lose_write_rate):
            return Response("upstream lost", 502)  # the write above was saved
        return response

    @app.get("/")
    async def docs():
        return Response("Fake TMS", media_type="text/plain")

    @app.post("/v1/sandbox/tenants", status_code=201)
    async def tenant():
        return {"tenant_id": "fake", "api_key": tms.make_tenant(), "ndr_events": tms.count}

    @app.get("/v1/ndr")
    async def ndrs(request: Request, status: str | None = None, page: int = 1, per_page: int = 50, awb: str | None = None):
        rows = tms.tenants[request.state.key]["ndrs"]
        if awb:
            hit = [{**r, "status": "open"} for r in rows if r["awb"] == awb]
            return {"data": hit, "page": 1, "per_page": 1, "total": len(hit), "next_page": None}
        if status == "closed":
            rows = []
        if tms.shift_pages and page == 3:
            tms.shift_pages = False
            tms.add_ndr(request.state.key, "ADDRESS_ISSUE", "en", "Late Arrival")
        per_page = max(1, min(per_page, 50))
        start = (page - 1) * per_page
        more = start + per_page < len(rows)
        return {"data": rows[start:start + per_page], "page": page, "per_page": per_page, "total": len(rows), "next_page": page + 1 if more else None}

    @app.get("/v1/pincodes/{pin}")
    async def pincode(pin: str):
        valid = bool(re.fullmatch(r"[1-9]\d{5}", pin))
        return {"pincode": pin, "valid": valid, "serviceable": valid and pin[:3] in {c[0] for c in CITIES.values()} and pin[3] == "0" or pin in ("411021", "302018", "641012", "226010") or pin == "201301"}

    @app.get("/v1/shipments/{awb}")
    async def shipment(awb: str, request: Request):
        s = tms.tenants[request.state.key]["ships"].get(awb)
        return s or error(404, "NOT_FOUND", "No such shipment")

    @app.post("/v1/webhooks", status_code=201)
    async def hook(request: Request):
        tms.tenants[request.state.key]["hooks"].append((await request.json())["url"])
        return {"ok": True}

    @app.post("/v1/sandbox/ndr", status_code=201)
    async def sandbox_ndr(request: Request):
        b = await request.json()
        return tms.add_ndr(request.state.key, b.get("reason_code", "CUSTOMER_NOT_REACHABLE"), b.get("language"), b.get("customer_name", "Demo Person"))

    @app.post("/v1/shipments/{awb}/{action}")
    async def write(awb: str, action: str, request: Request):
        t = tms.tenants[request.state.key]
        s = t["ships"].get(awb)
        if not s:
            return error(404, "NOT_FOUND", "No such shipment")
        body = await request.json()
        idem = request.headers.get("idempotency-key")
        if idem and idem in t["idem"]:
            return t["idem"][idem]
        event, detail = "", ""
        if action == "reattempt":
            if s["opted_out"]:
                return error(409, "OPTED_OUT", "Customer opted out of messages")
            try:
                d = date.fromisoformat(body.get("date", ""))
            except ValueError:
                return error(422, "BAD_DATE", "bad date")
            if not 0 <= (d - tms.ist_today()).days <= 3:
                return error(422, "BAD_DATE", "date out of range")
            if d.weekday() == 6:
                return error(422, "SUNDAY", "No deliveries on Sunday")
            if body.get("slot") not in ("morning", "afternoon", "evening"):
                return error(422, "BAD_SLOT", "slot must be morning, afternoon or evening")
            s.update(status="REATTEMPT_SCHEDULED", next_attempt={"date": body["date"], "slot": body["slot"]})
            event, detail = "REATTEMPT_SCHEDULED", f"{body['date']} {body['slot']}"
        elif action == "address":
            if not (await pincode(str(body.get("pincode"))))["serviceable"]:
                return error(422, "NOT_SERVICEABLE", "We do not deliver to this pincode")
            s["address"] = {k: body.get(k) for k in ("line1", "landmark", "city", "pincode")}
            event, detail = "ADDRESS_UPDATED", f"{body['line1']}, {body['pincode']}"
        elif action == "payment-mode":
            s["payment_mode"], s["payment_link"] = "PREPAID_PENDING", f"https://pay.example/{awb}"
            event, detail = "PAYMENT_LINK_SENT", s["payment_link"]
        elif action == "rto":
            s["status"], event, detail = "RTO_CONFIRMED", "RTO_CONFIRMED", body.get("reason", "")
        elif action == "opt-out":
            s["opted_out"], event = True, "CUSTOMER_OPTED_OUT"
        else:
            return error(404, "NOT_FOUND", "No such route")
        s["timeline"].append({"at": datetime.now(UTC).isoformat().replace("+00:00", "Z"), "event": event, "detail": detail})
        t["writes"].append((awb, action, body))
        result = copy.deepcopy({k: v for k, v in s.items() if k not in ("timeline", "brand", "cod_amount")})
        if idem:
            t["idem"][idem] = result
        return result

    return app


_local = FakeTms()
_local.open_access = True
_local.error_rate, _local.lose_write_rate = 0.05, 0.1
app = create_fake(_local)
