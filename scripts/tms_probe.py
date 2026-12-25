"""Learn how the TMS sandbox really behaves. Uses a new throwaway tenant and prints facts, never the key.

    uv run python -m scripts.tms_probe
"""
from __future__ import annotations

import json
import time
import uuid
from collections import deque
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

BASE = "https://d2fx6o52qv8n2b.cloudfront.net"
IST = ZoneInfo("Asia/Kolkata")
calls: deque[float] = deque()
http = httpx.Client(base_url=BASE, timeout=30)
flaky: list[str] = []


def call(method: str, path: str, body=None, key: str | None = None, tries: int = 6):
    """Returns the first answer that is not a 5xx, timeout or 429. Notes every failure on the way."""
    headers = {"Idempotency-Key": key} if key else {}
    r = None
    for _ in range(tries):
        while len(calls) >= 24 and time.monotonic() - calls[0] < 61:
            time.sleep(1)
        while calls and time.monotonic() - calls[0] >= 61:
            calls.popleft()
        calls.append(time.monotonic())
        try:
            r = http.request(method, path, json=body, headers=headers)
        except httpx.HTTPError as exc:
            flaky.append(f"{method} {type(exc).__name__}")
            continue
        if r.status_code == 429:
            flaky.append(f"429 retry-after={r.headers.get('retry-after')}")
            time.sleep(float(r.headers.get("retry-after", 5)))
        elif r.status_code >= 500:
            flaky.append(f"{method} {r.status_code} {r.text[:80]}")
            time.sleep(0.5)
        else:
            break
    return r


def show(label: str, r) -> dict:
    try:
        data = r.json()
    except Exception:
        data = {"raw": r.text[:200]}
    text = json.dumps(data, ensure_ascii=False)
    print(f"\n## {label}\n{r.status_code} {text[:1500]}")
    return data


def day(offset: int) -> str:
    return (datetime.now(IST) + timedelta(days=offset)).date().isoformat()


def new_ndr(reason: str = "CUSTOMER_NOT_REACHABLE", language: str = "en", label: str | None = None) -> dict:
    r = call("POST", "/v1/sandbox/ndr", {"reason_code": reason, "language": language, "customer_name": "Test Person"})
    data = show(label, r) if label else r.json()
    return data.get("ndr", data)


def main() -> None:
    r = httpx.post(BASE + "/v1/sandbox/tenants", json={"name": "probe-" + uuid.uuid4().hex[:6]}, timeout=30)
    data = r.json()
    secret = next(v for k, v in data.items() if "key" in k.lower())
    print("tenant", r.status_code, "fields", sorted(data))
    http.headers["Authorization"] = f"Bearer {secret}"

    page = show("NDR list, first page", call("GET", "/v1/ndr?per_page=2"))
    print("envelope", {k: v for k, v in page.items() if not isinstance(v, list)})
    for n in (100, 500):
        r = call("GET", f"/v1/ndr?per_page={n}").json()
        rows = next(v for v in r.values() if isinstance(v, list))
        print(f"per_page={n} returned {len(rows)}", {k: v for k, v in r.items() if not isinstance(v, list)})
    show("unknown awb filter", call("GET", "/v1/ndr?awb=NOPE"))
    show("unknown shipment", call("GET", "/v1/shipments/NOPE"))
    show("bad key", httpx.get(BASE + "/v1/ndr", headers={"Authorization": "Bearer nope"}, timeout=30))

    a, b = new_ndr(label="sandbox ndr 1"), new_ndr("ADDRESS_ISSUE", "ta", "sandbox ndr 2")
    phones = [x.get("customer", {}).get("phone") for x in (a, b)]
    print("same phone on both test NDRs:", phones[0] == phones[1])
    awb = a["awb"]
    show("shipment before", call("GET", f"/v1/shipments/{awb}"))

    offsets = range(0, 7)
    sunday = next(o for o in offsets if (datetime.now(IST) + timedelta(days=o)).weekday() == 6)
    good = next(o for o in (1, 2, 3) if o != sunday)
    other = next(o for o in (3, 2, 1) if o not in (sunday, good))
    book = f"/v1/shipments/{awb}/reattempt"
    show(f"Sunday (+{sunday})", call("POST", book, {"date": day(sunday), "slot": "evening"}, uuid.uuid4().hex))
    show("past date", call("POST", book, {"date": day(-1), "slot": "evening"}, uuid.uuid4().hex))
    show("4 days ahead", call("POST", book, {"date": day(4), "slot": "evening"}, uuid.uuid4().hex))
    show("bad slot", call("POST", book, {"date": day(good), "slot": "night"}, uuid.uuid4().hex))
    key = uuid.uuid4().hex
    show("valid booking", call("POST", book, {"date": day(good), "slot": "evening", "note": "probe"}, key))
    show("same key, same body", call("POST", book, {"date": day(good), "slot": "evening", "note": "probe"}, key))
    show("same key, different body", call("POST", book, {"date": day(other), "slot": "morning"}, key))
    show("shipment after", call("GET", f"/v1/shipments/{awb}"))
    show("new key, second booking", call("POST", book, {"date": day(other), "slot": "morning"}, uuid.uuid4().hex))
    show("RTO after booking", call("POST", f"/v1/shipments/{awb}/rto", {"reason": "probe"}, uuid.uuid4().hex))
    show("shipment after those", call("GET", f"/v1/shipments/{awb}"))

    awb = b["awb"]
    address = {"line1": "Flat 1, Test Street", "landmark": "Test Park", "city": b["address"]["city"], "pincode": b["address"]["pincode"]}
    for pin in (b["address"]["pincode"], "560038", "999999", "56003", "110999"):
        show(f"pincode {pin}", call("GET", f"/v1/pincodes/{pin}"))
    path = f"/v1/shipments/{awb}/address"
    show("address bad pincode", call("POST", path, {**address, "pincode": "999999"}, uuid.uuid4().hex))
    show("address no landmark", call("POST", path, {k: v for k, v in address.items() if k != "landmark"}, uuid.uuid4().hex))
    show("address ok", call("POST", path, address, uuid.uuid4().hex))
    show("shipment after address", call("GET", f"/v1/shipments/{awb}"))
    show("ndr after address", call("GET", f"/v1/ndr?awb={awb}"))
    show("re-attempt after address", call("POST", f"/v1/shipments/{awb}/reattempt", {"date": day(good), "slot": "morning"}, uuid.uuid4().hex))

    c = new_ndr("COD_NOT_READY", "hi")
    show("prepaid", call("POST", f"/v1/shipments/{c['awb']}/payment-mode", {"mode": "prepaid"}, uuid.uuid4().hex))
    show("shipment after prepaid", call("GET", f"/v1/shipments/{c['awb']}"))
    d = new_ndr("CUSTOMER_REFUSED", "hinglish")
    show("rto", call("POST", f"/v1/shipments/{d['awb']}/rto", {"reason": "customer refused"}, uuid.uuid4().hex))
    show("re-attempt after rto", call("POST", f"/v1/shipments/{d['awb']}/reattempt", {"date": day(good), "slot": "morning"}, uuid.uuid4().hex))
    e = new_ndr()
    show("opt-out", call("POST", f"/v1/shipments/{e['awb']}/opt-out", {}, uuid.uuid4().hex))
    show("opt-out again", call("POST", f"/v1/shipments/{e['awb']}/opt-out", {}, uuid.uuid4().hex))
    show("shipment after opt-out", call("GET", f"/v1/shipments/{e['awb']}"))
    show("re-attempt after opt-out", call("POST", f"/v1/shipments/{e['awb']}/reattempt", {"date": day(good), "slot": "morning"}, uuid.uuid4().hex))
    print("\n## failures met along the way\n", flaky)


if __name__ == "__main__":
    main()
