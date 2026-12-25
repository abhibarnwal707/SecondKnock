"""Every word the bot says comes from config/templates/*.yaml."""
from __future__ import annotations

from datetime import date
from functools import lru_cache

import yaml

from app.config import ROOT

DAY = {
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
    "ta": ["திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"],
}
MONTH = {
    "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"],
    "hi": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
    "ta": ["ஜனவரி", "பிப்ரவரி", "மார்ச்", "ஏப்ரல்", "மே", "ஜூன்", "ஜூலை", "ஆகஸ்ட்", "செப்டம்பர்", "அக்டோபர்", "நவம்பர்", "டிசம்பர்"],
}
SLOT = {
    "en": {"morning": "morning", "afternoon": "afternoon", "evening": "evening"},
    "hinglish": {"morning": "subah", "afternoon": "dopahar", "evening": "shaam"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "evening": "மாலை"},
}
OR = {"en": " or ", "hinglish": " ya ", "hi": " या ", "ta": " அல்லது "}


@lru_cache
def load() -> dict[str, dict[str, str]]:
    out = {}
    for lang in ("en", "hinglish", "hi", "ta"):
        out[lang] = yaml.safe_load((ROOT / "config" / "templates" / f"{lang}.yaml").read_text(encoding="utf-8"))
    return out


@lru_cache
def load_formal() -> dict[str, dict[str, str]]:
    """Wording that differs for brands with a formal tone. Anything missing uses the normal text."""
    return yaml.safe_load((ROOT / "config" / "templates" / "formal.yaml").read_text(encoding="utf-8"))


def say_date(d: date, lang: str) -> str:
    base = lang if lang in DAY else "en"
    return f"{DAY[base][d.weekday()]}, {d.day} {MONTH[base][d.month - 1]}"


def say_slot(slot: str, lang: str) -> str:
    return SLOT[lang][slot]


def either(items: list[str], lang: str) -> str:
    return ", ".join(items[:-1]) + OR[lang] + items[-1] if len(items) > 1 else "".join(items)


def render(key: str, lang: str, tone: str = "friendly", **params) -> str:
    """Dates, slots and lists are given as values and worded here, in the customer's language."""
    words = {}
    for name, value in params.items():
        if isinstance(value, date):
            value = say_date(value, lang)
        elif name == "slot":
            value = say_slot(value, lang)
        elif name == "days":
            value = either([say_date(d, lang) for d in value], lang)
        elif name == "slots":
            value = either([say_slot(x, lang) for x in value], lang)
        words[name] = value
    text = load_formal().get(lang, {}).get(key) if tone == "formal" else None
    said = (text or load()[lang][key]).format(**words)
    return said[:1].upper() + said[1:]
