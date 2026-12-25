from __future__ import annotations

import re

from app.agent.text import has, words

LANGUAGES = ("en", "hinglish", "hi", "ta")
CITY_LANGUAGE = {"chennai": "ta", "coimbatore": "ta", "lucknow": "hi", "patna": "hi", "jaipur": "hi", "delhi": "hi", "mumbai": "hi"}

HINGLISH = words(
    "hai", "hain", "hoon", "hu", "tha", "thi", "haan", "han", "haa", "nahi", "nahin", "nhi", "nai", "mat", "kal", "aaj", "parso", "parson",
    "subah", "subha", "dopahar", "dopeher", "dophar", "shaam", "sham", "raat", "ko", "ka", "ki", "ke", "se", "mein", "mai", "main", "mera", "meri",
    "mujhe", "maine", "aap", "aapka", "tum", "log", "kya", "kyun", "kyu", "kaun", "kab", "kaise", "karo", "kardo", "karna", "karta", "karti", "karke", "kar", "bhej", "bhejo",
    "bhejna", "bhejiye", "do", "dena", "lunga", "lungi", "aana", "aao", "aa", "jao", "chahiye", "chaiye", "wapas", "vapas", "ghar", "galat", "sahi", "theek", "thik",
    "paas", "phir", "toh", "bhaiya", "bhai", "paisa", "paise", "nakad", "batao", "ek", "accha", "acha", "abhi", "bekaar", "bekar", "pagal", "ji", "kuch", "koi", "yeh", "ye", "woh", "wo",
    "hi nahi", "band", "gaya", "baje", "tareekh", "somvar", "mangalvar", "budhvar", "guruvar", "shukravar", "shanivar", "bilkul", "pehle", "dimaag", "aur", "lekin", "saamne", "samne", "pata")
# "do", "main", "se", "hi", "han", "ek" and similar also occur in English, so they never decide alone.
WEAK = {"do", "main", "ke", "ko", "ka", "ki", "se", "ye", "hu", "aa", "mat", "band", "mai", "wo", "sham", "ek", "han", "log", "pagal"}
TAMIL_ROMAN = words(
    "naalai", "nalaiku", "naalaikku", "nalaikku", "naalaiku", "marunaal", "innaiku", "indru", "venum", "vendum", "vendam", "venam", "venaam", "illa", "illai", "aama", "aamaa", "amam",
    "seri", "sari", "kaalai", "kaalaila", "maalai", "maalaila", "saayangalam", "madhiyam", "mathiyam", "anuppunga", "vaanga", "varunga", "panam", "enakku", "ennoda", "veetu", "veedu",
    "pakkathula", "pakkam", "irukku", "irukken", "panna", "pannunga", "thiruppi", "mudiyuma", "mudiyathu", "nalla", "niruthu", "niruthunga", "anuppatheenga", "yaru", "enna", "naan", "neenga")
ENGLISH = words(
    "the", "is", "it", "it's", "its", "i", "i'm", "i'll", "my", "me", "you", "your", "yes", "please", "want", "wants", "don't", "dont", "not", "tomorrow", "today", "morning", "evening", "afternoon",
    "correct", "wrong", "this", "that", "can", "could", "will", "what", "when", "who", "have", "was", "are", "come", "deliver", "address", "sorry", "cancel", "order", "send", "and", "after", "for", "why", "return", "need", "never", "nobody", "no")


def detect(text: str) -> str | None:
    """Language of a message, or None when it is neutral ("ok", "STOP", a pincode)."""
    tamil, hindi = len(re.findall(r"[\u0b80-\u0bff]", text)), len(re.findall(r"[\u0900-\u097f]", text))
    if tamil or hindi:
        return "ta" if tamil >= hindi else "hi"
    low = text.lower()
    bare = re.sub(r"[^\w\s]", "", low).strip()
    if bare in {"ok", "okay", "stop", "yes", "no", "ha", "k", "hello", "hi", "thanks"}:
        return "en" if bare in {"yes", "no"} else None
    if has(TAMIL_ROMAN, low):
        return "ta"
    found = {w.lower() for w in re.findall(HINGLISH, low)}
    english = len(re.findall(ENGLISH, low))
    strong = found - WEAK
    if strong or (len(found) >= 2 and english == 0):
        return "hinglish"
    return "en" if english else None


def opening_language(preferred: str | None, city: str, allowed: tuple[str, ...] | list[str] = LANGUAGES) -> str:
    code = (preferred or "").strip().lower()
    aliases = {"hindi": "hi", "tamil": "ta", "english": "en", "hi-latn": "hinglish"}
    code = aliases.get(code, code)
    if code not in LANGUAGES:
        code = CITY_LANGUAGE.get(city.strip().lower(), "en")
    return code if code in allowed else "en"
