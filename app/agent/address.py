"""Address parsing. It runs only on our side: address messages never go to the LLM."""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.agent.text import normalise, words

CITY_BY_PREFIX = {"400": "Mumbai", "110": "Delhi", "560": "Bengaluru", "302": "Jaipur", "411": "Pune", "641": "Coimbatore",
                  "226": "Lucknow", "500": "Hyderabad", "600": "Chennai", "800": "Patna"}
CITY_NAMES = {"mumbai": "Mumbai", "bombay": "Mumbai", "मुंबई": "Mumbai", "மும்பை": "Mumbai", "delhi": "Delhi", "new delhi": "Delhi", "दिल्ली": "Delhi", "नई दिल्ली": "Delhi",
              "bengaluru": "Bengaluru", "bangalore": "Bengaluru", "बेंगलुरु": "Bengaluru", "பெங்களூரு": "Bengaluru", "jaipur": "Jaipur", "जयपुर": "Jaipur", "pune": "Pune", "पुणे": "Pune",
              "coimbatore": "Coimbatore", "கோயம்புத்தூர்": "Coimbatore", "கோவை": "Coimbatore", "kovai": "Coimbatore", "lucknow": "Lucknow", "लखनऊ": "Lucknow", "hyderabad": "Hyderabad", "हैदराबाद": "Hyderabad",
              "chennai": "Chennai", "madras": "Chennai", "சென்னை": "Chennai", "patna": "Patna", "पटना": "Patna"}

PIN_WORD = r"(?:pin\s?-?code|pincode|pin|postal code|zip|पिन\s?कोड|पिन|பின்\s?கோடு|பின்)"
PLACE = words("flat", "house", "h\\.? ?no", "door", "plot", "villa", "bungalow", "apartments?", "apts?", "block", "tower", "wing", "floor", "sector", "phase", "nagar", "street", "st", "road", "rd", "lane", "gali", "cross",
              "main road", "colony", "society", "enclave", "extension", "layout", "chowk", "marg", "vihar", "park", "building", "bldg", "bhavan", "bhawan", "nivas", "niwas", "cottage", "residency", "heights", "makan", "ghar number",
              "मकान", "फ्लैट", "गली", "नगर", "रोड", "सेक्टर", "प्लॉट", "कॉलोनी", "मोहल्ला", "चौक", "मार्ग") + r"|தெரு|நகர்|வீடு|வீட்டு எண்|சாலை|பிளாட்|கதவு எண்"
NAMED_HOME = words("villa", "bungalow", "bhavan", "bhawan", "nivas", "niwas", "cottage", "house", "apartments?", "residency", "heights", "निवास", "भवन")
LANDMARK_BEFORE = re.compile(
    r"(?:^|(?<=[\s,]))(?P<kw>near(?:\s?by)?(?:\s+to)?|landmark(?:\s+is)?|land mark|next to|close to|nearest landmark(?:\s+is)?|लैंडमार्क|அடையாளம்|opposite(?:\s+to)?|opp\.?|behind|in front of|beside)\s*[:\-]?\s+(?P<x>.+)$", re.I)
KEEP_PREPOSITION = re.compile(r"^(opp|behind|in front)", re.I)
LANDMARK_AFTER = re.compile(
    r"^(?P<x>.+?)\s*(?P<kw>\s(?:ke|k)\s+(?:paas|pass|pas|saamne|samne|piche|peeche|bagal mein)|\s(?:के|की)\s+(?:पास|सामने|पीछे|बगल में)|\s?அருகில்|\s?அருகே|\s?பக்கத்தில்|\s?எதிரில்|\s+pakkathula|\s+pakkathil|\s+arugil|\s+kitta)(?=$|\s|\W)", re.I)
KEEP_POSITION = re.compile(r"sa+mne|pi+che|peeche|सामने|पीछे|எதிரில்", re.I)
LEAD = re.compile(
    r"^(?:(?:hi|hello|sorry|please|pls|ok|okay|yes|no|haan|ji|actually|kindly|and|aur|और|மற்றும்|मेरा|माफ़ कीजिए|मैं)[\s,]+)*"
    r"(?:(?:it is|it's|its|it should be|this is|use|use this|deliver (?:it )?to|send (?:it )?to|change (?:it )?to|update (?:it )?to|i live (?:at|in)|(?:mera|hamara|humara|मेरा|हमारा)(?=\s+(?:ghar|makan|flat|house|घर|मकान|फ्लैट))|(?:my|our) (?:flat|house|home|place|door|building)(?: no\\.?| number)? is|"
    r"(?:my |the |mera |full |new |correct |right |sahi |naya |poora |pura |updated |delivery |ghar ka )*(?:address|addr|adress|pata|location)(?: is| hai| should be)?|"
    r"(?:मेरा |सही |नया |पूरा )*पता(?: है)?|(?:சரியான |என் |புதிய |முழு )*முகவரி)\s*[:\-,]?\s*)+", re.I)
TAIL = re.compile(r"[\s,]*(?:hai|है|hain|please|pls|thanks|thank you|only|sir|madam|bhaiya|ji|ஆகும்)\s*$", re.I)
NOISE = re.compile(r"wrong|incorrect|missing|galat|incomplete|not correct|गलत|ग़लत|அதிகம்|தவறு|தப்பு|सही नहीं|sahi nahi|changed|shifted|moved|badal|\?$|can you|please (?:note|update|change)|update (?:the |my )?address|change (?:the |my )?address", re.I)
PLAIN = re.compile(r"^(?:no|yes|ok|okay|nahi|haan|sorry|wait|actually|नहीं|हाँ|हां|இல்லை|ஆம்|மன்னிக்கவும்|माफ़ कीजिए)$", re.I)
CONTACT = re.compile(r"(?<![\w])(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")


@dataclass
class Parts:
    line1: str | None = None
    landmark: str | None = None
    pincode: str | None = None
    bad_pincode: str | None = None  # looked like a pincode but is not 6 digits
    city: str | None = None
    leftover: str = ""

    def __bool__(self) -> bool:
        return bool(self.line1 or self.landmark or self.pincode or self.bad_pincode)

    def values(self) -> dict[str, str]:
        return {k: v for k in ("line1", "landmark", "pincode", "city") if (v := getattr(self, k))}


def valid_pincode(value: str) -> bool:
    return re.fullmatch(r"[1-9]\d{5}", value) is not None


def _take_pincode(text: str, expecting: bool) -> tuple[str, str | None, str | None]:
    """Remove the pincode from the text. Returns (rest, good, bad)."""
    text = CONTACT.sub(" ", text)
    m = re.search(PIN_WORD + r"\W{0,3}(?:is|hai|no\.?|number|है)?\W{0,3}(\d[\d \-]*\d|\d)(?!\w)", text, re.I)
    if m:
        digits = re.sub(r"\D", "", m[1])
        rest = text[:m.start()] + "," + text[m.end():]
        return (rest, digits, None) if valid_pincode(digits) else (rest, None, digits)
    hits = list(re.finditer(r"(?<![\w/\-])([1-9]\d{5}|[1-9]\d{2} \d{3})(?![\w/\-]|\s?\d)", text))
    if hits:
        m = hits[-1]
        return text[:m.start()] + "," + text[m.end():], m[1].replace(" ", ""), None
    # A bare 5 or 7 digit number (4 to 8 when we just asked for a pincode) is a mistyped pincode.
    span = "4,8" if expecting else "5,7"
    for m in re.finditer(r"(?<![\w/\-])(\d{" + span + r"})(?![\w/\-])", text):
        before, after = text[:m.start()].rstrip(), text[m.end():].strip(" .,!")
        if expecting or ((not before or before[-1] in ",;:\n-") and not after) or re.search(r",\s*$", before):
            return text[:m.start()] + "," + text[m.end():], None, m[1]
    return text, None, None


def _clean(s: str) -> str:
    s = LEAD.sub("", s.strip(" ,.;:-\"'"))
    for _ in range(3):
        s = TAIL.sub("", s).strip(" ,.;:-\"'")
    return s


def _split_city(s: str) -> tuple[str, str | None]:
    """"MG Road Pune" becomes ("MG Road", "Pune")."""
    m = re.search(r"\s(" + "|".join(k for k in CITY_NAMES if k.isascii()) + r")$", s, re.I)
    return (s[:m.start()].strip(" ,"), CITY_NAMES[m[1].lower()]) if m else (s, None)


def looks_like_address(text: str) -> bool:
    return bool(re.search(PLACE, text, re.I) and re.search(r"\d", text)) or bool(re.search(r",.*,", text) and re.search(r"\d", text))


def parse(raw: str, expecting: str | None = None, is_other=lambda s: False) -> Parts:
    """`expecting` is the field we just asked for. `is_other` says a segment is about something else, such as a time."""
    text = normalise(raw)
    out = Parts()
    text, out.pincode, out.bad_pincode = _take_pincode(text, expecting == "pincode")
    text = re.sub(PIN_WORD + r"(?=\W|$)(?:\W+(?:is|hai|है))?", " ", text, flags=re.I) if out.pincode or out.bad_pincode else text
    # Protect dots that do not end a sentence: "H.No.", "St.", "Dr."
    text = re.sub(r"\b(h|no|st|dr|mr|mrs|opp|apt|bldg|rd|ave|h\.no|a|b|c|d|e|m\.g|m|g)\.", lambda m: m[0][:-1] + "\u2024", text, flags=re.I)
    sentences = [s.strip() for s in re.split(r"[.।!?\n]+", text) if s.strip()]
    pieces: list[str] = []
    others: list[str] = []
    for sentence in sentences:
        if NOISE.search(sentence) and not re.search(r"\d", sentence):
            colon = sentence.split(":", 1)
            if len(colon) == 1 or not colon[1].strip():
                others.append(sentence)
                continue
            sentence = colon[1]
        body = LEAD.sub("", sentence)
        for seg in re.split(r"[,;]", body):
            seg = _clean(seg.replace("\u2024", "."))
            if NOISE.search(seg) and not re.search(r"\d", seg):
                others.append(seg)
            elif seg and not PLAIN.match(seg):
                pieces.append(seg)

    line: list[str] = []
    for seg in pieces:
        if seg.lower() in CITY_NAMES:
            out.city = CITY_NAMES[seg.lower()]
            continue
        if m := LANDMARK_BEFORE.search(seg):
            head, name, kw = seg[:m.start()].strip(" ,-"), _clean(m["x"]), m["kw"]
            if is_other(name) and not re.search(PLACE, name, re.I):
                others.append(seg)
                continue
            if head:
                line.append(head)
            name = re.sub(r"^(?:the|a|an)\s+(?=\w)", "", name, flags=re.I)
            name, found = _split_city(name)
            out.city = found or out.city
            out.landmark = f"{kw[0].upper()}{kw[1:]} {name}" if KEEP_PREPOSITION.match(kw) else name
            continue
        if m := LANDMARK_AFTER.search(seg):
            name = m["x"].strip()
            # "Flat 302 Sector 21 SBI ATM ke paas" has no comma: the landmark is what follows the last number.
            if (n := re.match(r"^(.*\d\w*)\s+(\D+)$", name)) and re.search(PLACE, n[1], re.I):
                line.append(n[1].strip())
                name = n[2].strip()
            out.landmark = f"{name} {m['kw'].strip()}" if KEEP_POSITION.search(m["kw"]) else name
            rest = _clean(seg[m.end():])
            if rest:
                others.append(rest)
            continue
        if is_other(seg) and not (re.search(PLACE, seg, re.I) and re.search(r"\d", seg)):
            others.append(seg)
            continue
        line.append(seg)

    candidate = ", ".join(line)
    if candidate:
        candidate, found = _split_city(candidate)
        out.city = found or out.city
    full = bool(re.search(r"\d", candidate) or re.search(NAMED_HOME, candidate, re.I)) and len(candidate) >= 4
    context = bool(re.search(PLACE, candidate, re.I)) or len(line) >= 2 or bool(out.pincode or out.bad_pincode or out.landmark)
    if candidate and expecting == "landmark" and not out.landmark and not (full and context and len(line) >= 2):
        out.landmark = candidate
    elif candidate and ((expecting in ("line1", "address") and full) or (full and context)):
        out.line1 = candidate
    elif candidate:
        others.append(candidate)
    out.leftover = ". ".join(others)
    if out.line1 and len(out.line1) > 200:
        out.line1 = out.line1[:200]
    if out.landmark and len(out.landmark) > 120:
        out.landmark = out.landmark[:120]
    return out


def merge_line1(old: str | None, new: str) -> str:
    """"No, House 5" after "House 4, MG Road" changes only the house number."""
    if old and "," in old and "," not in new and re.match(r"^\W*(?:(?:house|flat|plot|door|h\.? ?no|no)\W*(?:no|number)?\W*)?[A-Z]?-?\d+\w?$", new, re.I):
        return ", ".join([new, *(x.strip() for x in old.split(",")[1:])])
    return new


def city_for(pincode: str, current: str, current_pincode: str = "") -> str | None:
    """City for a pincode. None means unknown, so the customer must tell us."""
    if known := CITY_BY_PREFIX.get(pincode[:3]):
        return known
    return current if current_pincode[:3] == pincode[:3] else None
