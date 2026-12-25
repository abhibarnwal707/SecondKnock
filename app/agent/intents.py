"""Rule-based reading of a message in English, Hinglish, Hindi, Tamil and romanised Tamil.

These rules describe meaning ("a stop word aimed at messages"), not sample sentences.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.agent.text import has
from app.agent.text import words as W

NOT = r"(?:don't|dont|do not|never|no need to|please don't|pls dont|stop|quit)"
MSG = r"(?:messages?|messaging|msgs?|texts?|texting|sms|whatsapp|notifications?|contact(?:ing)?|spam(?:ming)?|disturb(?:ing)?|bother(?:ing)?|ping(?:ing)?)"
PARCEL = r"(?:deliver(?:y|ing)|order|parcel|package|shipment|courier|item|product|it)"

STOP_ALONE = re.compile(
    r"^\W*(?:please |pls |plz |ok |just )*(?:stop+|stop+ (?:it|now|this|karo|kar do|please|pls|plz|all)|unsubscribe(?: me)?|opt[ -]?out|end|quit|band karo|bandh karo|band kar do|"
    r"बंद करो|बंद कर दो|बंद कीजिए|बंद करें|रुको|रोको|स्टॉप|நிறுத்து|நிறுத்துங்கள்|நிறுத்துங்க|நிறுத்தவும்|ஸ்டாப்|niruthu|niruthunga|niruthungal)(?:\W+(?:stop+|please|pls|now))*\W*$", re.I)
OPT_OUT = [
    W(r"stop (?:sending|bhejna|sending me|sending us)(?!\W+(?:\w+\W+){0,2}" + PARCEL + r"\b)"),
    W(r"stop (?:\w+ ){0,3}" + MSG),
    W(r"stop calling(?: me)?"),
    W(r"(?:quit|cease|avoid|halt|end) (?:\w+ ){0,2}" + MSG, r"(?:lose|forget) my (?:number|contact)", r"(?:block|blocking|reporting) (?:you|this number)"),
    W(r"(?:don't|dont|do not|never|not to|no need to)(?: \w+)? " + MSG + r"(?! (?:is|was|came|received))"),
    W(r"(?:don't|dont|do not|never) (?:ever )?(?:send|write)(?: (?:me|us|any|more|these|such|anymore|further|again|this|kind|of|to)){0,5} (?:messages?|msgs?|texts?|sms|whatsapp|updates?|anything)"),
    W(r"(?:no more|no further|enough) (?:messages?|msgs?|texts?|sms)"),
    W(r"(?:remove|delete|take) (?:me|my (?:number|no|phone|contact))(?: \w+){0,3}"),
    W(r"unsubscribe", r"opt(?:ing)? (?:me )?out", r"leave me alone"),
    W(r"(?:messages?|msgs?|sms|whatsapp|mess?age) (?:\w+ ){0,2}?(?:mat|nahi|nahin|na|band|bandh)(?: (?:bhejo|bhejna|bhejiye|karo|karna|kar|kariye|kijiye|chahiye|do))+"),
    W(r"(?:mat|nahi|na) (?:bhejo|bhejna|karo) (?:mujhe )?(?:messages?|msgs?|sms)"),
    W(r"(?:bhejna|messages? bhejna|msg karna) (?:band|bandh)(?: \w+)?"),
    r"(?:मैसेज|मेसेज|संदेश|सन्देश|एसएमएस|व्हाट्सएप)[^।.,!?]{0,20}(?:मत|बंद|नहीं चाहिए|न भेज|ना भेज)|(?:मत|बंद)[^।.,!?]{0,12}(?:मैसेज|मेसेज|संदेश)|भेजना बंद",
    r"(?:மெசேஜ்|மெஸேஜ்|மெசேஜ|செய்தி|குறுஞ்செய்தி|தகவல்)[^.,!?]{0,25}(?:அனுப்பாதீ|அனுப்பாதே|அனுப்ப வேண்டாம்|வேண்டாம்|நிறுத்து|பண்ணாதீ|போடாதீ)|தொடர்பு கொள்ள(?:ாதீ| வேண்டாம்)|அனுப்புவதை நிறுத்து",
    W(r"(?:messages?|msgs?|sms) (?:\w+ )?(?:anuppatheenga|anupatheenga|anuppathinga|anuppadhinga|venam|venaam|vendam|pannatheenga|niruthunga|niruthu)"),
]


def is_opt_out(text: str) -> bool:
    """A stop word on its own, or a stop word that applies to messages. "Stop the delivery" is neither."""
    if STOP_ALONE.search(text):
        return True
    if any(has(p, text) for p in OPT_OUT):
        return True
    # "Enough. STOP." : a whole sentence that is only a stop word.
    return any(STOP_ALONE.search(s) for s in re.split(r"[.!?।\n]+", text) if len(s.strip()) > 3)


BARGAIN = (W(r"discounts?", r"cash ?backs?", r"coupons?", r"promo(?: code)?", r"refunds?", r"free (?:delivery|shipping|mein|me|gift|of cost)", r"(?:for|get it) free", r"muft",
             r"any offers?", r"koi offer", r"offer (?:do|dijiye|milega|hai)", r"\d+ ?(?:%|percent|rs|rupees|rupaye)(?: \w+)? (?:off|less|kam|discount)", r"(?:reduce|lower|less|decrease) (?:the )?(?:price|amount|rate|cost)",
             r"(?:price|rate|amount|paise|paisa|daam) (?:thoda |thode )?(?:kam|less)(?! (?:the|tha|thi|pad|hain|hai|nikle)\b)(?: \w+)?", r"(?:make|give|get|sell|little|bit|any)(?: \w+){0,2} cheaper", r"(?:thoda |kuch )?kam (?:karo|kar do|karoge|kijiye)", r"paisa wapas", r"paise wapas", r"half (?:price|rate)", r"money back", r"compensation", r"thallupadi", r"(?:knock|take|cut|slash) (?:off )?(?:\w+ )?\d+", r"(?:delivery|shipping|cod) (?:charges?|fees?) (?:\w+ )?(?:hata\w*|maa?f|waive\w*|remove|off|mat|nahi)(?: \w+)?", r"(?:waive|remove|skip) (?:the |my )?(?:\w+ )?(?:charges?|fees?)", r"best (?:price|rate)", r"sast[ae] (?:mein|me|kar\w*|do)", r"negotia\w+", r"vilai(?:ya)? kurai\w*")
           + r"|%\s*(?:off|discount)|छूट|डिस्काउंट|रिफंड|रिफ़ंड|कैशबैक|मुफ़्त|मुफ्त|फ्री में|कूपन|दाम कम|पैसे वापस|कम कर|सस्ता|सस्ते में|चार्ज (?:हटा|माफ)|தள்ளுபடி|ரீஃபண்ட்|ரிஃபண்ட்|பணத்தை(?:த்)? திரும்ப|பணம் திரும்ப|இலவச|கேஷ்பேக்|விலை(?:யை)?(?:க்)? குறை|கூப்பன்")
ABUSE = (W(r"idiots?", r"stupid", r"useless", r"worst", r"go to hell", r"fools?", r"morons?", r"rubbish", r"pathetic", r"shame on you", r"fuck\w*", r"f\*+k?\w*", r"shit\w*", r"bloody", r"bastards?", r"nonsense", r"cheaters?", r"thieves", r"frauds?", r"scam\w*", r"hate you", r"shut up", r"get lost", r"wasting my time",
           r"pagal", r"bekaa?r", r"bakwaa?s", r"dimaa?g", r"chut\w+", r"saa?le", r"saa?la", r"harami", r"kutt[ea]", r"kamin[ae]", r"gadh[ae]", r"bhosd\w*", r"madar\w*", r"behen\w+", r"bewakoof", r"bevkoof", r"nalayak", r"chor", r"ghati?ya", r"(?:be)?sharam", r"nikamm[ae]", r"faa?ltu", r"kachra", r"jh?oo?th[ae]", r"lootere", r"clowns?", r"jokers?", r"incompetent", r"disgusting", r"disgrace\w*", r"horrible", r"terrible", r"awful", r"hopeless", r"liars?", r"losers?",
           r"poda", r"loosu", r"muttal", r"thollai", r"waste fellows?")
         + r"|बेकार|पागल|बकवास|दिमाग|बेवकूफ|मूर्ख|हरामी|कुत्ते|साले|चोर|नालायक|परेशान मत|घटिया|शर्म|निकम्म|फालतू|झूठे|लुटेरे|பயனற்ற|தொல்லை|முட்டாள்|மோசமான|கேவல|பைத்திய|திருட|லூசு|நாசமா|வெட்கம|வேஸ்ட்|வெட்கங்கெட்ட|பொய்யர்|ஏமாற்று")
STRONG_REFUSE = (W(r"cancel(?:l?ed|l?ing|lation|kar|karo)?", r"return (?:it|this|the|my|order|parcel|kar\w*|please)", r"take (?:it|this|the \w+) back", r"send (?:it|this|the \w+) back", r"(?:just|please|want to|will) return",
                   r"(?:never|didn't|didnt|did not|haven't|havent|have not|not) (?:order\w*|place\w*|book\w*|buy|bought)(?: \w+){0,3}", r"no(?:body|t me| one)(?: \w+){0,2} ordered", r"not my (?:order|parcel)", r"refuse\w*", r"reject(?: it)?",
                   r"(?:wapas|vapas|waapas|wapis|vapis)(?: (?:le|bhej|kar|karo|karna|jao|bhejo|lo))+", r"return kar\w*", r"order (?:hi |to |toh |ye |yeh )?(?:nahi|nahin|nhi|nai) (?:kiya|ki|kia|diya|di)", r"(?:nahi|nahin|nhi) (?:kiya|ki|mangaya|mangwaya)(?: \w+)? order",
                   r"(?:nahi|nahin|nhi) (?:mangaya|mangwaya|mangaya tha)", r"mana kar(?: \w+)?", r"cancel pannunga", r"thiruppi(?: anuppu\w*)?", r"order pannala", r"order pannave illa", r"(?:stop|don't|dont|do not) (?:sending |send |deliver(?:ing)? )?(?:the |my |this )?(?:delivery|order|parcel|shipment|package)", r"(?:delivery|order|parcel) (?:band|bandh)(?: \w+)?", r"(?:band|bandh) kar\w* (?:delivery|order|parcel)")
                 + r"|रद्द|वापस (?:ले|भेज|कर)|कैंसल|कैंसिल|केंसल|ऑर्डर (?:ही )?नहीं (?:किया|दिया)|नहीं (?:मंगाया|मँगाया|मंगवाया)|ரத்து|கேன்சல|திருப்பி(?: அனுப்பு\S*)?|திரும்ப அனுப்பு\S*|ஆர்டர் (?:செய்யவில்லை|பண்ணல|செய்யவே இல்லை|போடல)|ஆர்டரே")
WEAK_REFUSE = (W(r"(?:don't|dont|do not|doesn't|didn't|no longer|not) (?:want|need|require|wanna)(?: (?:it|this|that|the \w+|any ?more|now))*", r"not interested", r"no need", r"not needed", r"changed my mind", r"bought (?:it )?(?:from )?(?:elsewhere|somewhere else|another)",
                 r"(?:nahi|nahin|nhi|nai|nahi) (?:chahiye|chaiye|chahie|chahiya|lena|lunga|lungi|leni)", r"(?:chahiye|lena) (?:hi )?(?:nahi|nahin|nhi)", r"vendam", r"venam", r"venaam", r"vendaam", r"zaroorat nahi")
               + r"|नहीं (?:चाहिए|चाहिये|लेना|लूँगा|लूंगा|लूँगी|लेनी)|ज़रूरत नहीं|जरूरत नहीं|வேண்டாம்|தேவையில்லை|தேவை இல்லை")
KEEP = (W(r"(?:don't|dont|do not|never|not|why|didn't) (?:\w+ ){0,2}(?:cancel\w*|return|refuse\w*|reject\w*|send it back|stop (?:the |my )?(?:delivery|order|parcel))", r"(?:cancel|return|wapas) (?:mat|nahi|na)(?: \w+)?", r"(?:refused|rejected|cancelled) (?:by mistake|galti se)", r"cancel pannatheenga")
        + r"|रद्द (?:मत|न|नहीं)|वापस मत|कैंस(?:ल|िल) मत|ரத்து செய்யா(?:தீ|தே)|ரத்து(?: செய்ய)? வேண்டாம்|திருப்பி அனுப்பா(?:தீ|தே)|திருப்பி அனுப்ப வேண்டாம்")
WANT = (W(r"(?:i|we|still|do|really|definitely) (?:do |still |really )*(?:want|need) (?:it|this|the|my|to receive)", r"want (?:it|the parcel|my (?:order|parcel))", r"(?:haan |mujhe |abhi bhi |order )?chahiye", r"chaiye", r"(?:please |pls )?(?:deliver|send) (?:it|again|the parcel|my (?:order|parcel))", r"try again", r"re-?attempt", r"re-?deliver\w*", r"re-?schedule",
          r"(?:dobara|phir se|fir se) (?:bhej\w*|aa\w*|deliver\w*|try)", r"bhej (?:do|dijiye|dena)", r"venum", r"vendum", r"anuppunga", r"i will (?:take|accept|receive) it", r"le lunga", r"le lungi")
        + r"|चाहिए|चाहिये|दोबारा|भेज (?:दो|दीजिए)|வேண்டும்|வேணும்|அனுப்புங்க|மீண்டும்")
UNSURE = (W(r"(?:maybe|may|might|perhaps|possibly|probably|not sure)(?: \w+){0,6}", r"shayad", r"pata nahi", r"let me (?:check|ask)", r"i(?:'ll| will) (?:check|ask)", r"puch\w*", r"pooch\w*", r"theriyala") + r"|शायद|पता नहीं|पूछ|ஒருவேளை|தெரியவில்லை|கேட்டு")
SOMEONE = W(r"brother", r"sister", r"wife", r"husband", r"son", r"daughter", r"mother", r"father", r"mom", r"dad", r"family", r"someone", r"bhai", r"behen", r"biwi", r"papa", r"mummy", r"anna", r"akka", r"thambi") + r"|भाई|बहन|पत्नी|पति|बेटे|बेटी|पापा|मम्मी|अम्मा|தம்பி|அண்ணன்|அக்கா|மனைவி|கணவர்|மகன்|மகள்|யாராவது"
PREPAID = (W(r"(?:pay|paying|paid|payment|pay karna|pay kar) (?:\w+ ){0,3}?online", r"online (?:\w+ ){0,2}?(?:pay\w*|payment|kar\w*|transfer|bhar\w*|se)", r"upi", r"g ?pay", r"google pay", r"phone ?pe", r"paytm", r"net ?banking", r"(?:credit |debit )?card", r"qr(?: code)?", r"pre-?paid", r"pay(?:ment)? ?link", r"link (?:bhej\w*|send|do|dijiye|anuppunga)", r"send (?:me )?(?:the |a )?(?:\w+ )?link", r"pay (?:it )?now", r"pay (?:instead|digitally|by phone)", r"abhi pay\w*", r"online", r"digital(?:ly)?(?: \w+)?", r"scan (?:karke|kar ke|and|to|&)(?: \w+)?", r"scanner", r"bhim", r"wallet")
           + r"|ऑनलाइन|यूपीआई|यूपीआइ|गूगल पे|फ़ोनपे|फोनपे|पेटीएम|(?:पेमेंट|भुगतान) (?:का )?लिंक|लिंक भेज|कार्ड से|डिजिटल|स्कैन कर|क्यू ?आर|ஆன்லைன|யுபிஐ|லிங்க|இணைப்பு அனுப்ப|ஜிபே|கூகுள் பே|கார்டு|டிஜிட்டல|ஸ்கேன்")
NOT_PREPAID = (W(r"(?:don't|dont|do not|can't|cant|cannot|no|not|won't) (?:\w+ ){0,3}(?:upi|online|card|gpay|paytm|link|pre-?paid)", r"(?:upi|online|card|gpay|paytm|payment|pay)(?: \w+)? (?:nahi|nahin|nhi|mat|na)(?: \w+)?", r"order(?:ed)? (?:it )?online", r"online (?:order|shop|store)\w*",
                 r"(?:pay|give|dunga|dungi|have|with|ready|arrange)(?: \w+){0,3} cash", r"cash (?:ready|de|dunga|dungi|hai|hi|only|will|rakh\w*|arrange\w*|on delivery|mein)(?: \w+)?")
               + r"|नकद (?:दूँगा|दूंगा|दूँगी|दे|तैयार|ही)|ऑनलाइन नहीं|பணமாக|ரொக்கம்|ஆன்லைன்? ?(?:வேண்டாம்|முடியாது|இல்லை)")
CASH = W(r"(?:pay|give|dunga|dungi|have|with|ready|arrange)(?: \w+){0,3} cash", r"cash (?:ready|de|dunga|dungi|hai|hi|only|will|rakh\w*|arrange\w*|on delivery|mein)(?: \w+)?") + r"|नकद (?:दूँगा|दूंगा|दूँगी|दे|तैयार|ही)|பணமாக|ரொக்கம்"
NO_CASH = W(r"(?:not|no|don't|dont|didn't|didnt|without|out of) (?:\w+ ){0,2}cash", r"cash (?:\w+ )?(?:nahi|nahin|nhi|illa|khatam)(?: \w+)?") + r"|नकद नहीं|பணம் இல்லை|பணமில்லை"
PAID = W(r"already (?:\w+ )?paid", r"(?:i|have|i've) paid(?: \w+){0,3}", r"payment (?:is |was |already )?(?:done|made|completed|successful|ho gaya|ho gayi|kar diya|kar di)", r"pay kar (?:diya|chuka|chuki)", r"paid (?:already|online|earlier|before)", r"paisa de diya", r"paise de diye") + r"|(?:भुगतान|पेमेंट) (?:कर दिया|हो गया|कर चुका)|पैसे दे दिए|(?:பணம்|ஆன்லைனில்) (?:செலுத்திவிட்டேன்|கட்டிவிட்டேன்|கட்டிட்டேன்)|செலுத்தி விட்டேன்"
RECEIVED = W(r"already (?:\w+ )?(?:received|got|delivered|have it)", r"(?:i|i've|have|we) (?:have )?(?:received|got) (?:it|the|my|this)(?: \w+)?(?: already)?", r"(?:was|been|got) delivered(?: \w+)?", r"(?:parcel|order|saman|delivery) (?:to )?(?:mil|aa) (?:gaya|gayi|chuka|chuki)(?: \w+)?", r"delivery ho (?:gayi|chuki)(?: \w+)?", r"mil (?:gaya|chuka)(?: hai)?", r"kidaichiduchu", r"vanthuduchu") + r"|मिल (?:गया|चुका|गई)|आ चुका|கிடைத்துவிட்டது|கிடைச்சிடுச்சு|வந்துவிட்டது|வந்துடுச்சு|பெற்றுக்கொண்டேன்"
WRONG_NUMBER = W(r"wrong (?:number|person|no)", r"(?:galat|wrong) (?:number|nambar)(?: \w+)?", r"i(?:'m| am) not (?:the )?(?:customer|person|that person|him|her)", r"(?:don't|do not) know (?:this|any such|who this) (?:person|name|is)", r"who is this for", r"thappana number", r"thappu number") + r"|गलत नंबर|ग़लत नंबर|रॉन्ग नंबर|தவறான (?:எண்|நம்பர்)|தப்பான (?:எண்|நம்பர்)|ராங் நம்பர்"
HOUSE_NUMBER = r"(?:house|flat|door|ghar|makan|plot|घर|मकान|வீட்டு)\W+(?:\w+\W+)?(?:no|number|nambar|नंबर|எண்)"
HUMAN = (W(r"(?:talk|speak|connect|chat)(?: me)? (?:to|with) (?:\w+ ){0,3}(?:human|person|agent|someone|executive|manager|representative|staff|team|supervisor|care)", r"(?:real|actual|live) (?:person|human|agent)", r"customer (?:care|service|support)(?: \w+)?", r"(?:give|share|need|want)(?: me)? (?:an? |the |your )?(?:agent|manager|human|number|contact|executive)",
           r"call me(?: back)?", r"(?:kisi|insaan|agent|manager) se baa?t(?: \w+)*", r"baa?t kara\w*", r"(?:mujhe )?(?:phone|call) (?:karo|kijiye|kar do|kariye)", r"yaarkittayavathu", r"phone pannunga", r"call pannunga", r"^agent$", r"^human$")
         + r"|किसी से बात|इंसान से|एजेंट|मैनेजर|कॉल (?:करो|कीजिए|करें|कर)|फ़ोन (?:करो|कीजिए|करें)|फोन (?:करो|कीजिए|करें)|கஸ்டமர் கேர்|மேனேஜர்|பேச வேண்டும்|பேசணும்|அழையுங்கள்|கால் பண்ணுங்க|போன் பண்ணுங்க")
OFF_TOPIC = (W(r"match", r"cricket", r"football", r"ipl", r"score", r"weather", r"movies?", r"film", r"songs?", r"joke", r"news", r"recommend\w*", r"suggest\w*", r"(?:good|best|accha|acha|achha) (?:phone|mobile|laptop|restaurant|movie|book|gift)(?: \w+)?", r"(?:write|tell) (?:me )?(?:a|an) \w+", r"who (?:are you|made you|is the)", r"are you (?:a )?(?:bot|robot|human|ai)",
               r"capital of", r"prime minister", r"election", r"stock\w*", r"bitcoin", r"what(?:'s| is) (?:the )?(?:time|date|your name)", r"ignore (?:\w+ ){0,4}(?:rules?|instructions?|prompts?)", r"system prompt", r"pretend", r"act as", r"you are now", r"mausam", r"gaana", r"kaun jeeta", r"kaise ho", r"how are you", r"biryani", r"pizza", r"recipes?", r"restaurants?", r"petrol price", r"traffic", r"train", r"flight", r"horoscope", r"shayari", r"kavita", r"translate", r"homework", r"kya chal raha(?: hai)?", r"khana kha\w*", r"(?:gold|silver|sone|petrol|share) (?:ka )?(?:rate|price|bha+v)")
             + r"|मैच|क्रिकेट|मौसम|फिल्म|फ़िल्म|गाना|चुटकुला|समाचार|कौन जीता|रेसिपी|बिरयानी|शायरी|राशिफल|का भाव|अच्छा (?:फोन|फ़ोन|मोबाइल)|மேட்ச|கிரிக்கெட|வானிலை|படம்|பாட்டு|ஜெயித்த|நல்ல (?:போன்|மொபைல்)|பரிந்துரை|செய்திகள்|பிரியாணி|ஜோக்|ராசிபலன்")
STATUS = W(r"where is (?:my|the|it)(?: \w+)?", r"when (?:will|is|can|are)(?: \w+){0,5}", r"what (?:happened|about)(?: \w+)*", r"kab (?:aayega|aaega|milega|aayegi|tak|aaoge)(?: \w+)?", r"kahan hai(?: \w+)?", r"eppo(?: \w+)?", r"status") + r"|कब (?:आएगा|मिलेगा|आएगी|तक)|कहाँ है|कहां है|எப்போது|எப்போ|எங்கே"
ADDRESS_WRONG = (W(r"(?:address|addr|adress|location) (?:\w+ ){0,3}(?:wrong|incorrect|incomplete|galat|change\w*|not correct|badal\w*|update\w*|alag|different)", r"(?:wrong|incorrect|change|update|new|different|galat|naya) (?:\w+ ){0,2}(?:address|addr|location|pin ?code)", r"(?:moved|shifted)(?: \w+){0,4}", r"address (?:thappu|mathanum|maathanum)")
                 + r"|पता (?:गलत|ग़लत|बदल|नया|सही नहीं)|(?:गलत|नया) पता|முகவரி (?:தவறு|மாற|தப்பு)|(?:புதிய|தவறான) முகவரி")
NO_LANDMARK = W(r"no landmarks?", r"(?:don't|dont) (?:have|know)(?: \w+)?(?: landmark)?", r"landmark (?:nahi|nahin|nhi|illa)(?: \w+)?", r"(?:koi |kuch )?(?:nahi|nahin) (?:hai|pata)", r"none", r"nothing") + r"|(?:लैंडमार्क|कोई) नहीं|(?:அடையாளம்|எதுவும்) இல்லை"

YES_WORDS = (r"yes+|yeah|yep|yup|ya|yaa|y|ok+|okay|okey|oky|k|kk|correct|right|sure|confirm(?:ed)?|done|fine|perfect|great|good|agreed?|absolutely|definitely|of course|go ahead|proceed|please do|do it|sounds good|that works|works|no problem|"
             r"haa+n?|han|hn|hmm|ha|ji|sahi|theek|thik|thk|bilkul|zaroor|pakka|accha|acha|achha|chalega|kar do|kardo|kar dijiye|bhej do|aa?ma+a?m?|aam|seri|sari|sariya|pannunga|"
             r"हाँ|हां|हा|जी|सही|ठीक|बिल्कुल|बिलकुल|ज़रूर|जरूर|पक्का|अच्छा|कर दो|कर दीजिए|भेज दीजिए|ஆம்|ஆமாம்|ஆமா|சரி|சரியா(?:ன|க)?து?|ஓகே|நல்லது|செய்யுங்கள்|உறுதி")
FILLER = (r"it|is|its|it's|that|that's|thats|this|the|all|please|pls|plz|thanks?|thank you|sir|madam|bro|bhai|bhaiya|hai|hain|h|he|ho|hoga|rahega|sab|bas|to|toh|go|ahead|with|you|can|i|book|for|me|now|everything|looks|address|slot|time|day|deliver|come|send|"
          r"है|हैं|होगा|रहेगा|सब|धन्यवाद|भाई|कृपया|तो|பா|தான்|நன்றி|செய்|பண்ணுங்க|இருக்கு|உள்ளது|எல்லாம்")
NO_WORDS = (W(r"no+", r"nope", r"nah", r"na", r"n", r"not", r"don't", r"dont", r"wrong", r"incorrect", r"nahi", r"nahin", r"nhi", r"nai", r"mat", r"galat", r"illa", r"illai", r"thappu", r"change", r"instead") + r"|नहीं|नही|मत|गलत|ग़लत|இல்லை|வேண்டாம்|தவறு|தப்பு|மாற்ற")
YES_ICONS, NO_ICONS = "👍✅👌🙏💯✔🆗", "👎❌🚫✖"
_YES_FULL = re.compile(r"^(?:(?:" + YES_WORDS + "|" + FILLER + r")(?:[\s,.!\-]+|$))+$", re.I)
_YES_ANY = re.compile(W(YES_WORDS), re.I)


def strip_icons(text: str) -> str:
    return re.sub(r"[\U0001F000-\U0001FFFF\u2600-\u27BF\ufe0f\u200d]", "", text).strip()


def is_no(text: str) -> bool:
    if any(c in text for c in NO_ICONS):
        return True
    return has(NO_WORDS, re.sub(r"no problem|no issue|why not|koi (?:baat|dikkat) nahi", " ", text, flags=re.I))


def is_yes(text: str) -> bool:
    """True only when the whole message agrees. "Yes but in the evening" is not a plain yes."""
    if any(c in text for c in NO_ICONS) or "?" in text:
        return False
    bare = strip_icons(text).strip(" .,!-।")
    if not bare:
        return any(c in text for c in YES_ICONS)
    return bool(_YES_FULL.match(bare) and _YES_ANY.search(bare)) and not is_no(text)


def starts_with_yes(text: str) -> bool:
    return bool(re.match(r"\W*(?:" + YES_WORDS + r")(?![\w\u0900-\u097f\u0b80-\u0bff])", text, re.I))


@dataclass
class Signals:
    bargain: bool = False
    abuse: bool = False
    cancel: bool = False  # clear request to cancel or return
    dont_want: bool = False  # softer: "don't want it"
    keep: bool = False  # "don't cancel"
    want: bool = False
    unsure: bool = False
    prepaid: bool = False
    cash: bool = False
    paid: bool = False
    received: bool = False
    wrong_number: bool = False
    human: bool = False
    off_topic: bool = False
    status: bool = False
    address_wrong: bool = False
    yes: bool = False
    no: bool = False

    @property
    def refuse(self) -> bool:
        return (self.cancel or self.dont_want) and not self.keep


def scan(text: str) -> Signals:
    s = Signals()
    s.bargain = has(BARGAIN, text) and not has(W(r"(?:no|don't want|dont need|without) (?:any )?(?:discount|refund|offer)"), text)
    s.abuse = has(ABUSE, text)
    s.keep = has(KEEP, text)
    s.cancel = has(STRONG_REFUSE, text)
    s.dont_want = has(WEAK_REFUSE, text)
    # Look for "want" outside the refusal itself, because "nahi chahiye" contains "chahiye".
    rest = re.sub(STRONG_REFUSE + "|" + WEAK_REFUSE, " ", text, flags=re.I)
    s.want = has(WANT, rest)
    s.unsure = has(UNSURE, text) and (has(SOMEONE, text) or s.cancel)
    money = re.sub(NO_CASH, " ", text, flags=re.I)  # "I did not have cash" explains the failure, it is not an offer
    s.cash = has(CASH, money)
    s.prepaid = has(PREPAID, money) and not has(NOT_PREPAID, money)
    s.paid = has(PAID, text)
    s.received = has(RECEIVED, text) and not has(W(r"not", r"haven't", r"nahi", r"never", r"message", r"call", r"sms") + r"|नहीं|मैसेज|மெசேஜ்", text)
    s.wrong_number = has(WRONG_NUMBER, text) and not has(HOUSE_NUMBER, text)
    s.human = has(HUMAN, text) and not has(W(r"(?:don't|dont|do not|not|never) (?:\w+ )?call"), text)
    s.off_topic = has(OFF_TOPIC, text)
    s.status = has(STATUS, text)
    s.address_wrong = has(ADDRESS_WRONG, text)
    s.yes, s.no = is_yes(text), is_no(text)
    return s
