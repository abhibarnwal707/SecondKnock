"""Check a running deployment through the test hooks, then read the TMS to confirm what was written.

    uv run python -m scripts.smoke_eval https://your-app.onrender.com

Makes a throwaway sandbox tenant. Uses about 30 TMS calls.
"""
from __future__ import annotations

import sys
import time
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

TMS = "https://d2fx6o52qv8n2b.cloudfront.net"
IST = ZoneInfo("Asia/Kolkata")
NAMES = {
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "hinglish": ["somvar", "mangalvar", "budhvar", "guruvar", "shukravar", "shanivar", "ravivar"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
    "ta": ["திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"],
}


def tms(client: httpx.Client, method: str, path: str, **kw) -> dict:
    for attempt in range(8):
        r = client.request(method, TMS + path, **kw)
        if r.status_code == 429:
            time.sleep(float(r.headers.get("retry-after", 5)) + 0.5)
        elif r.status_code >= 500:
            time.sleep(0.5 * 2**attempt)
        else:
            r.raise_for_status()
            return r.json()
    raise SystemExit("TMS did not answer")


def main() -> int:
    base = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
    client = httpx.Client(timeout=90)
    health = client.get(base + "/healthz")
    print("healthz", health.status_code)
    key = tms(client, "POST", "/v1/sandbox/tenants", json={"name": "smoke-" + uuid.uuid4().hex[:6]})["api_key"]
    auth = {"Authorization": f"Bearer {key}"}
    today = datetime.now(IST).date()
    day = next(d for d in (today + timedelta(days=i) for i in (1, 2)) if d.weekday() != 6)
    name = {k: v[day.weekday()] for k, v in NAMES.items()}

    def booked(slot):
        return lambda s: s["next_attempt"] == {"date": day.isoformat(), "slot": slot} and sum(e["event"] == "REATTEMPT_SCHEDULED" for e in s["timeline"]) == 1

    cases = [
        ("English booking", "CUSTOMER_NOT_REACHABLE", "en", [f"Please come on {name['en']} evening", "Yes, correct"], booked("evening")),
        ("Hinglish booking", "FUTURE_DELIVERY_REQUESTED", "hinglish", [f"{name['hinglish']} subah bhej do", "Haan sahi hai"], booked("morning")),
        ("Hindi prepaid", "COD_NOT_READY", "hi", ["क्या मैं ऑनलाइन भुगतान कर सकता हूँ?", "हाँ, सही है"], lambda s: s["payment_mode"].startswith("PREPAID")),
        ("Tamil return", "CUSTOMER_REFUSED", "ta", ["வேண்டாம், ரத்து செய்யுங்கள்", "ஆம், சரி"], lambda s: s["status"] == "RTO_CONFIRMED"),
        ("5-digit pincode", "ADDRESS_ISSUE", "en", ["House 14, 2nd Cross, Kamaraj Nagar, near SBI ATM, pincode 56003", "Sorry, it is 560038", "Yes"],
         lambda s: s["address"] == {"line1": "House 14, 2nd Cross, Kamaraj Nagar", "landmark": "SBI ATM", "city": "Bengaluru", "pincode": "560038"}),
        ("STOP", "CUSTOMER_NOT_REACHABLE", "en", ["STOP", "hello?"], lambda s: s["opted_out"] is True),
    ]
    failed = 0
    for title, reason, language, turns, good in cases:
        ndr = tms(client, "POST", "/v1/sandbox/ndr", headers=auth, json={"reason_code": reason, "language": language, "customer_name": "Test Person"})
        started = time.monotonic()
        r = client.post(base + "/api/eval/conversations", json={"awb": ndr["awb"], "tms_api_key": key})
        r.raise_for_status()
        chat, slowest = r.json(), time.monotonic() - started
        replies = []
        for t in turns:
            started = time.monotonic()
            r = client.post(f"{base}/api/eval/conversations/{chat['conversation_id']}/messages", json={"text": t})
            r.raise_for_status()
            slowest = max(slowest, time.monotonic() - started)
            replies.append([m["text"] for m in r.json()["messages"]])
        ok = bool(chat["messages"]) and good(tms(client, "GET", f"/v1/shipments/{ndr['awb']}", headers=auth)) and (title != "STOP" or (len(replies[0]) == 1 and not replies[1]))
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {title}  (slowest reply {slowest:.1f}s)")
        if not ok:
            print("   ", replies)
    print("all passed" if not failed else f"{failed} failed")
    return failed


if __name__ == "__main__":
    sys.exit(main())
