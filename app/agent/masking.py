"""What may be sent to the LLM, and in what form."""
from __future__ import annotations

import re

from app.agent.address import CITY_NAMES, PIN_WORD, PLACE
from app.agent.text import has, normalise, words

ADDRESS_HINT = PLACE + "|" + words("near", "opposite", "behind", "landmark", "ke paas", "ke samne", "ke saamne", "के पास", "के सामने", "address is", "live at", "live in", "pakkathula") + r"|அருகில்|அருகே|எதிரில்|" + PIN_WORD + r"\W*\d"
SKIP_TOKENS = {"road", "street", "nagar", "colony", "main", "stage", "sector", "cross", "lane", "phase", "layout"}


def may_send(text: str, stored_address: str, waiting_for_address: bool) -> bool:
    """False means the message could hold an address, so it stays with us."""
    text = normalise(text)
    if waiting_for_address or len(text) > 400:
        return False
    if re.search(r"\d[\d\s-]{3,}\d", text) or has(ADDRESS_HINT, text):
        return False
    tokens = {t for t in re.findall(r"\w{4,}", stored_address.lower()) if t not in SKIP_TOKENS and not t.isdigit()}
    if tokens & set(re.findall(r"\w{4,}", text.lower())):
        return False
    return not any(has(words(re.escape(c)), text) for c in CITY_NAMES)


def mask(text: str, name: str = "", awb: str = "") -> str:
    text = normalise(text)
    text = re.sub(r"https?://\S+|www\.\S+", "[LINK]", text, flags=re.I)
    text = re.sub(r"[\w.+-]+@[\w.-]+", "[EMAIL]", text)  # also covers UPI ids such as name@bank
    if awb:
        text = re.sub(re.escape(awb), "[AWB]", text, flags=re.I)
    text = re.sub(r"\b(?:DLV|NDR)\w{5,}\b", "[AWB]", text, flags=re.I)
    text = re.sub(r"(?:\+?91[\s-]?)?(?<!\d)[6-9](?:[\s-]?\d){9}(?!\d)", "[PHONE]", text)
    text = re.sub(r"(?<!\d)\d(?:[\s-]?\d){3,}(?!\d)", "[NUMBER]", text)
    for part in sorted(re.findall(r"\w{3,}", name), key=len, reverse=True):
        text = re.sub(words(re.escape(part)), "[NAME]", text, flags=re.I)
    # People introduce others by name: "my name is ...", "this is ...", "mera naam ... hai"
    text = re.sub(r"(?i)\b((?:my name is|this is|i am|i'm|mera naam|naam)\s+)([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]+)?)", lambda m: m[1] + "[NAME]" if m[2][0].isupper() else m[0], text)
    return text
