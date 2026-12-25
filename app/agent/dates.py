"""Dates and slots. Everything is computed here in India time; the LLM never produces a date."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from app.agent.text import words

SLOTS = ("morning", "afternoon", "evening")
SLOT_START = {"morning": 9, "afternoon": 12, "evening": 16}  # [ASSUME]
MAX_DAYS = 3

W = words
# Longer phrases first, because some contain shorter ones.
RELATIVE: list[tuple[str, int]] = [
    (W(r"day after tom+or+ow", r"day after tmrw", r"day after"), 2),
    (r"நாளை\s*மறு\s*நாள்|நாளைக்கு\s*மறு\s*நாள்|மறுநாள்", 2),
    (W(r"na+lai(?:ku|kku)?\s*maru\s*na+l", r"marunaal"), 2),
    (W(r"pa?rso+n?", r"परसों", r"परसो"), 2),
    (W(r"(?:in|after)\s+(?:2|two) days", r"(?:2|do) din (?:baad|bad|mein)", r"दो दिन (?:बाद|में)", r"2 दिन (?:बाद|में)"), 2),
    (r"(?:2|இரண்டு|ரெண்டு) நாள்", 2),
    (W(r"(?:in|after)\s+(?:3|three) days", r"(?:3|teen) din (?:baad|bad|mein)", r"तीन दिन (?:बाद|में)", r"3 दिन (?:बाद|में)", r"narson?", r"tarson?", r"नरसों"), 3),
    (r"(?:3|மூன்று|மூணு) நாள்", 3),
    (W(r"tom+or+ow", r"tomorow", r"tommorow", r"tmrw", r"tmr", r"tmw", r"2moro", r"2morrow", r"kal", r"कल"), 1),
    (r"நாளை(?:க்கு)?", 1),
    (W(r"na+lai(?:ku|kku)?", r"naliku"), 1),
    (W(r"today", r"tonight", r"aaj", r"aj", r"आज", r"inn?aiku", r"innaikku", r"indru"), 0),
    (r"இன்று|இன்னைக்கு|இன்றைக்கு", 0),
]
DAYS = [
    [r"mon(?:day)?", "somvar", "somwar", "सोमवार", "திங்கள்", r"thinga(?:l|t)(?:\s?ki[lz]h?amai)?"],
    [r"tue(?:s|sday)?", "mangalvar", "mangalwar", "मंगलवार", "செவ்வாய்", r"sevvai(?:\s?ki[lz]h?amai)?"],
    [r"wed(?:nesday)?", "budhvar", "budhwar", "बुधवार", "புதன்", r"bud?h?an(?:\s?ki[lz]h?amai)?"],
    [r"thu(?:rs|rsday)?", "guruvar", "guruwar", "गुरुवार", "गुरूवार", "வியாழன்", "வியாழக்கிழமை", r"viya[lz]h?a[nk]?(?:\s?ki[lz]h?amai)?"],
    [r"fri(?:day)?", "shukravar", "shukrawar", "शुक्रवार", "வெள்ளி", r"velli(?:\s?ki[lz]h?amai)?"],
    [r"sat(?:urday)?", "shanivar", "shaniwar", "शनिवार", "சனி", r"sani(?:\s?ki[lz]h?amai)"],
    [r"sun(?:day)?", "ravivar", "raviwar", "itvar", "itwar", "रविवार", "इतवार", "ஞாயிறு", "ஞாயிற்று", r"n(?:y|j)a+yi(?:ru|ttru)?(?:\s?ki[lz]h?amai)?"],
]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|जनवरी|दिसंबर)"
SLOT_WORDS = {
    "morning": W("mornings?", "subah", "subha", "subhah", "savere", "saver[ea]", "सुबह", "सवेरे", "ka+lai(?:la|yil)?") + r"|காலை",
    "afternoon": W("after ?noons?", "noon", "lunch ?time", "dopahar", "dopeher", "dophar", "dopehar", "दोपहर", "ma[dt]hiyam") + r"|மதியம்|மதிய|பிற்பகல்",
    "evening": W("evenings?", "eve", "tonight", "night", "shaam", "sham", "shyam", "raat", "शाम", "रात", "maalai(?:la|yil)?", "sa+yanga+lam") + r"|மாலை|சாயங்கால|இரவு",
}
# Times given relative to something else. Rewritten to a plain slot word before parsing.
SPOKEN_SLOTS = [
    (W(r"(?:before|by) (?:noon|lunch|12)(?: ?(?:pm|noon))?", r"first half", r"lunch (?:se|ke) pehle", r"(?:dopahar|khane) (?:se|ke) pehle", r"लंच से पहले", r"दोपहर से पहले", r"खाने से पहले") + r"|மதியத்து?க்கு முன்\S*", " morning "),
    (W(r"(?:after|post) (?:lunch|noon|12)(?: ?(?:pm|noon))?", r"second half", r"(?:lunch|khane) ke baad", r"लंच के बाद", r"खाने के बाद") + r"|சாப்பாட்டுக்கு (?:பிறகு|அப்புறம்)", " afternoon "),
    (W(r"after (?:work|office|sunset|school)(?: hours)?", r"office ke baad", r"ऑफ़?िस के बाद", r"दफ्तर के बाद") + r"|(?:ஆபீஸ்|வேலை) முடிந்து", " evening "),
]
# "दो बजे", "das baje", "பத்து மணிக்கு": spoken hours become digits.
HOURS = {1: "ek|एक|ஒரு", 2: "do|दो|இரண்டு|ரெண்டு", 3: "teen|तीन|மூன்று|மூணு", 4: "cha+r|चार|நான்கு|நாலு", 5: "pa+nch|पाँच|पांच|ஐந்து|அஞ்சு", 6: "che?h?|छह|छः|छे|ஆறு", 7: "sa+t|सात|ஏழு",
         8: "a+th|आठ|எட்டு", 9: "nau|नौ|ஒன்பது", 10: "das|दस|பத்து", 11: "gyara+h?|ग्यारह|பதினொரு|பதினோரு", 12: "ba+ra+h?|बारह|பன்னிரண்டு"}
UNTIL_BEFORE = re.compile(W("till", "until", "til", "upto", "up to", "before") + r"\W*$", re.I)
UNTIL_AFTER = re.compile(r"^\W*(?:ko |ki |की |को )?" + W("tak", "तक", "se pehle", "से पहले") + r"|^\S*\s?வரை", re.I)
ANY_TIME = W("any ?time", "kabhi bhi", "kisi bhi (?:time|samay|waqt)", "whenever", "all day", "whole day", "poora din", "कभी भी", "किसी भी समय") + r"|எப்போது வேண்டுமானாலும்|எப்ப வேணும்னாலும்"
CLOCK = re.compile(r"(?<![\d/])(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.|baje|bje|o'?clock|बजे|மணி)", re.I)
NEG_AFTER = re.compile(r"^\W*(?:\w+\W+){0,3}?" + W("not", "won't", "wont", "can't", "cant", "cannot", "nahi", "nahin", "nhi", "nai", "mat", "नहीं", "मत", "busy", "vendam", "venam", "mudiyathu") + r"|^[^,.!?]{0,25}(?:வேண்டாம்|முடியாது|இல்லை|இருக்க மாட்டேன்)", re.I)
NEG_BEFORE = re.compile(W("not", "won't", "wont", "don't", "dont", "can't", "cant", "cannot", "except", "isn't") + r"(?:\W+\w+){0,2}\W*$", re.I)
PAST_AFTER = re.compile(r"^[^,.!?।]{0,45}?" + W("tha", "thi", "gaya", "gayi", "aaya", "aaye", "था", "थी", "थे", "गया", "आया", "आए"), re.I)
FUTURE = W("aana", "aao", "aa jao", "aaiye", "bhej", "bhejo", "bhejna", "bhejiye", "chalega", "theek", "thik", "आना", "आइए", "भेज", "ठीक")


@dataclass
class When:
    dates: list[date] = field(default_factory=list)  # candidates the customer wants
    slots: list[str] = field(default_factory=list)
    excluded: list[date] = field(default_factory=list)
    any_time: bool = False

    @property
    def date(self) -> date | None:
        return self.dates[0] if len(self.dates) == 1 else None

    @property
    def slot(self) -> str | None:
        return self.slots[0] if len(self.slots) == 1 else None

    def __bool__(self) -> bool:
        return bool(self.dates or self.slots or self.any_time)


def _month_day(today: date, day: int, month: int | None, year: int | None = None) -> date | None:
    """Next date with this day (and month), rolling over month and year ends."""
    for step in range(0, 13):
        index = today.month - 1 + step
        y, m = today.year + index // 12, index % 12 + 1
        if month and m != month:
            continue
        try:
            d = date(year or y, m, day)
        except ValueError:
            continue
        if d >= today or year:
            return d
    return None


def _date_spans(text: str, today: date) -> list[tuple[int, int, date]]:
    spans: list[tuple[int, int, date]] = []

    def add(m: re.Match, d: date | None) -> None:
        if d and not any(m.start() < e and s < m.end() for s, e, _ in spans):
            spans.append((m.start(), m.end(), d))

    for m in re.finditer(r"(?<![\d/])(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?(?![\d/])", text):
        day, month, year = int(m[1]), int(m[2]), int(m[3]) if m[3] else None
        if 1 <= month <= 12 and 1 <= day <= 31:
            add(m, _month_day(today, day, month, 2000 + year if year and year < 100 else year))
    for m in re.finditer(r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?\s*(?:of\s+)?" + MONTH + r"(?!\w)", text, re.I):
        name = m[2].lower()[:3]
        add(m, _month_day(today, int(m[1]), MONTHS.index(name) + 1 if name in MONTHS else (1 if m[2] == "जनवरी" else 12)))
    for m in re.finditer(r"(?<!\w)" + MONTH + r"\s*(\d{1,2})(?:st|nd|rd|th)?(?![\d:])", text, re.I):
        name = m[1].lower()[:3]
        if name in MONTHS:
            add(m, _month_day(today, int(m[2]), MONTHS.index(name) + 1))
    for m in re.finditer(r"(?<!\w)(\d{1,2})\s*(?:st|nd|rd|th|tareekh|tarikh|तारीख|ஆம் தேதி|தேதி)(?!\w)", text, re.I):
        if 1 <= int(m[1]) <= 31:
            add(m, _month_day(today, int(m[1]), None))
    for pattern, offset in RELATIVE:
        for m in re.finditer(pattern, text, re.I):
            add(m, today + timedelta(days=offset))
    for index, names in enumerate(DAYS):
        roman = [n for n in names if not re.match(r"[\u0b80-\u0bff]", n)]
        tamil = [n for n in names if re.match(r"[\u0b80-\u0bff]", n)]
        for m in re.finditer(W(*roman) + "|" + "|".join(tamil) if tamil else W(*roman), text, re.I):
            # "sun" and "sat" are also ordinary words, so short forms count only in short messages.
            if m[0].lower() in ("sun", "sat", "wed", "mon") and (len(text.split()) > 6 or re.search(r"\bthe\s+$", text[:m.start()], re.I)):
                continue
            ahead = (index - today.weekday()) % 7
            if ahead == 0 and re.search(r"(next|agle|agla|अगले)\s*$", text[:m.start()], re.I):
                ahead = 7
            add(m, today + timedelta(days=ahead))
    return sorted(spans)


def _wanted(text: str, spans: list[tuple[int, int, object]]) -> tuple[list, list]:
    """Split mentions into wanted and ruled out ("not tomorrow", "kal nahi", "kal main nahi tha")."""
    keep, drop = [], []
    for i, (start, end, value) in enumerate(spans):
        nxt = spans[i + 1][0] if i + 1 < len(spans) else len(text)
        prev = spans[i - 1][1] if i else 0
        after = re.split(r"[,.;!?।\n]|\b(?:but|lekin|par|and|aur)\b|लेकिन|पर ", text[end:nxt])[0]
        before = re.split(r"[,.;!?।\n]|\b(?:but|lekin)\b", text[prev:start])[-1]
        negative = NEG_AFTER.search(after) or NEG_BEFORE.search(before)
        past = PAST_AFTER.search(after) and not re.search(FUTURE, after, re.I)
        (drop if negative or past else keep).append(value)
    unique = list(dict.fromkeys(keep))
    return unique, [d for d in dict.fromkeys(drop) if d not in unique]


def _slot_from_clock(hour: int, unit: str) -> str:
    unit = unit.lower().replace(".", "")
    if unit == "pm" and hour < 12:
        hour += 12
    elif unit not in ("am", "pm") and 1 <= hour <= 8:
        hour += 12  # "5 baje" means 5 pm for a delivery
    return "morning" if hour < 12 else "afternoon" if hour < 16 else "evening"


def parse_when(text: str, today: date) -> When:
    for pattern, plain in SPOKEN_SLOTS:
        text = re.sub(pattern, plain, text, flags=re.I)
    for hour, names in HOURS.items():
        text = re.sub(r"(?<![\w\u0900-\u097f\u0b80-\u0bff])(?:" + names + r")\s+(?=baje|bje|बजे|மணி)", f"{hour} ", text, flags=re.I)
    spans = _date_spans(text, today)
    if len({d for _, _, d in spans}) > 1:  # "away till Friday, come Saturday": Friday is not the request
        firm = [(s, e, d) for s, e, d in spans if not UNTIL_BEFORE.search(text[:s]) and not UNTIL_AFTER.search(text[e:])]
        wanted_spans = firm or spans
    else:
        wanted_spans = spans
    dates, excluded = _wanted(text, wanted_spans)
    # Hide date phrases, so "day after" cannot be read as part of a time.
    masked = text
    for s, e, _ in spans:
        if text[s:e].lower() != "tonight":
            masked = masked[:s] + " " * (e - s) + masked[e:]
    slot_spans = [(m.start(), m.end(), name) for name, p in SLOT_WORDS.items() for m in re.finditer(p, masked, re.I)]
    slot_spans += [(m.start(), m.end(), _slot_from_clock(int(m[1]), m[3])) for m in CLOCK.finditer(masked) if int(m[1]) <= 24]
    slots, _ = _wanted(masked, sorted(slot_spans))
    if len(dates) > 1 and len(slots) == 1:  # "salary comes tomorrow, bring it Friday evening": the date in the clause with the time
        start = 0
        for clause in re.split(r"([,.;!?।\n])", text):
            here = {d for s, e, d in wanted_spans if start <= s < start + len(clause) and d in dates}
            if len(here) == 1 and any(start <= s < start + len(clause) for s, _, _ in slot_spans):
                dates = list(here)
                break
            start += len(clause)
    if len(dates) > 1 and re.search(W("instead", "no", "sorry", "actually", "wait", "rather", "nahi", "नहीं") + "|இல்லை|மன்னிக்கவும்", text, re.I):
        dates = dates[-1:]
    if len(slots) > 1 and re.search(W("instead", "no", "sorry", "actually", "wait", "rather", "nahi", "नहीं") + "|இல்லை|மன்னிக்கவும்", text, re.I):
        slots = slots[-1:]
    return When(dates, slots, excluded, bool(re.search(ANY_TIME, text, re.I)) and not slots)


def problem(d: date, today: date) -> str | None:
    if d.weekday() == 6:
        return "sunday"
    if not 0 <= (d - today).days <= MAX_DAYS:
        return "range"
    return None


def open_slots(d: date, now: datetime) -> list[str]:
    """Slots that have not started yet."""
    if d != now.date():
        return list(SLOTS)
    return [s for s in SLOTS if now.hour < SLOT_START[s]]


def valid_days(now: datetime) -> list[date]:
    days = [now.date() + timedelta(days=i) for i in range(MAX_DAYS + 1)]
    return [d for d in days if d.weekday() != 6 and open_slots(d, now)]


def alternatives(d: date, now: datetime) -> list[date]:
    """Nearest valid day before and after the requested one."""
    days = valid_days(now)
    before, after = [x for x in days if x < d], [x for x in days if x > d]
    return ([before[-1]] if before else []) + ([after[0]] if after else [])
