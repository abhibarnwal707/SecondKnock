"""Shared text helpers."""
from __future__ import annotations

import re
import unicodedata

_DIGITS = {ord(c): str(i % 10) for i, c in enumerate("०१२३४५६७८९௦௧௨௩௪௫௬௭௮௯")}


def normalise(text: str) -> str:
    """NFC, plain digits, straight quotes, single spaces. Keeps case."""
    text = unicodedata.normalize("NFC", text).translate(_DIGITS)
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"[\u200b-\u200f\ufeff]", "", text)
    return re.sub(r"[ \t\u00a0]+", " ", text).strip()


def has(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.I) is not None


def words(*items: str) -> str:
    """Whole-word alternation for Roman and Devanagari text. \\b is unreliable around Indic vowel signs."""
    return r"(?<![\w\u0900-\u097f])(?:" + "|".join(items) + r")(?![\w\u0900-\u097f])"
