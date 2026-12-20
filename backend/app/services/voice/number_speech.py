"""Say numbers the way a Hindi speaker does, for the Hindi voice.

The Hindi voices stumble on digits: they skip them, read them in English mid-sentence, or
read "4:30" as "four colon thirty". So in Hindi mode every number is written out in
Devanagari words before synthesis:

- times: "4:30 PM" -> "शाम साढ़े चार बजे", "10:15" -> "सवा दस बजे", "7 am" -> "सुबह सात बजे"
- dates: "20/12/2026" -> "बीस दिसंबर दो हज़ार छब्बीस", "5 Dec" -> "पाँच दिसंबर"
- amounts in the Indian system: "1,50,000" -> "एक लाख पचास हज़ार", "1500" -> "पंद्रह सौ"
- halves as people say them: "1.5" -> "डेढ़", "2.5" -> "ढाई", "3.5" -> "साढ़े तीन"
- other decimals: "3.14" -> "तीन दशमलव एक चार"
- phone numbers, OTPs and other long codes digit by digit: "98765 43210"
- ordinals: "1st" -> "एक"

Runs after ``speak_symbols``, so "₹500" is already "500 रुपये" and "50%" "50 परसेंट".
"""

import re

_ONES = [
    "शून्य",
    "एक",
    "दो",
    "तीन",
    "चार",
    "पाँच",
    "छह",
    "सात",
    "आठ",
    "नौ",
    "दस",
    "ग्यारह",
    "बारह",
    "तेरह",
    "चौदह",
    "पंद्रह",
    "सोलह",
    "सत्रह",
    "अठारह",
    "उन्नीस",
    "बीस",
    "इक्कीस",
    "बाईस",
    "तेईस",
    "चौबीस",
    "पच्चीस",
    "छब्बीस",
    "सत्ताईस",
    "अट्ठाईस",
    "उनतीस",
    "तीस",
    "इकतीस",
    "बत्तीस",
    "तैंतीस",
    "चौंतीस",
    "पैंतीस",
    "छत्तीस",
    "सैंतीस",
    "अड़तीस",
    "उनतालीस",
    "चालीस",
    "इकतालीस",
    "बयालीस",
    "तैंतालीस",
    "चवालीस",
    "पैंतालीस",
    "छियालीस",
    "सैंतालीस",
    "अड़तालीस",
    "उनचास",
    "पचास",
    "इक्यावन",
    "बावन",
    "तिरेपन",
    "चौवन",
    "पचपन",
    "छप्पन",
    "सत्तावन",
    "अट्ठावन",
    "उनसठ",
    "साठ",
    "इकसठ",
    "बासठ",
    "तिरेसठ",
    "चौंसठ",
    "पैंसठ",
    "छियासठ",
    "सड़सठ",
    "अड़सठ",
    "उनहत्तर",
    "सत्तर",
    "इकहत्तर",
    "बहत्तर",
    "तिहत्तर",
    "चौहत्तर",
    "पचहत्तर",
    "छिहत्तर",
    "सतहत्तर",
    "अठहत्तर",
    "उन्यासी",
    "अस्सी",
    "इक्यासी",
    "बयासी",
    "तिरासी",
    "चौरासी",
    "पचासी",
    "छियासी",
    "सत्तासी",
    "अट्ठासी",
    "नवासी",
    "नब्बे",
    "इक्यानवे",
    "बानवे",
    "तिरानवे",
    "चौरानवे",
    "पंचानवे",
    "छियानवे",
    "सत्तानवे",
    "अट्ठानवे",
    "निन्यानवे",
]

_MONTHS = [
    "जनवरी",
    "फ़रवरी",
    "मार्च",
    "अप्रैल",
    "मई",
    "जून",
    "जुलाई",
    "अगस्त",
    "सितंबर",
    "अक्टूबर",
    "नवंबर",
    "दिसंबर",
]
_MONTH_ABBR = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}  # fmt: skip

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def hindi_number(n: int) -> str:
    """``n`` in Hindi words, Indian system (सौ, हज़ार, लाख, करोड़)."""
    if n < 0:
        return "माइनस " + hindi_number(-n)
    if n < 100:
        return _ONES[n]
    if 1100 <= n < 2000 and n % 1000:  # "पंद्रह सौ", "उन्नीस सौ निन्यानवे"
        rest = n % 100
        return f"{_ONES[n // 100]} सौ" + (f" {_ONES[rest]}" if rest else "")
    parts = []
    for size, word in ((10**7, "करोड़"), (10**5, "लाख"), (1000, "हज़ार"), (100, "सौ")):
        if n >= size:
            parts.append(f"{hindi_number(n // size)} {word}")
            n %= size
    if n:
        parts.append(_ONES[n])
    return " ".join(parts)


def digit_by_digit(digits: str) -> str:
    return " ".join(_ONES[int(d)] for d in digits if d.isdigit())


def _decimal(whole: str, fraction: str) -> str:
    w = int(whole)
    if fraction == "5":
        if w == 1:
            return "डेढ़"
        if w == 2:
            return "ढाई"
        if w >= 3:
            return f"साढ़े {hindi_number(w)}"
    return f"{hindi_number(w)} दशमलव {digit_by_digit(fraction)}"


# ── Times ────────────────────────────────────────────────────────────────────

_PERIOD_WORDS = r"सुबह|दोपहर|शाम|रात|subah|dopahar|shaam|sham|raat"
_BAJE = r"(?:\s*(?:बजे|बज|baje))?"
_CLOCK = re.compile(
    rf"(?:\b({_PERIOD_WORDS})\s+)?(?<![\d:])(\d{{1,2}}):(\d{{2}})(?![\d:])"
    rf"(?:\s*([AaPp])\.?\s?[Mm]\b\.?)?{_BAJE}"
)
_HOUR_AMPM = re.compile(
    rf"(?:\b({_PERIOD_WORDS})\s+)?(?<![\d:.])(\d{{1,2}})\s*([AaPp])\.?\s?[Mm]\b\.?{_BAJE}"
)
_ROMAN_PERIOD = {"subah": "सुबह", "dopahar": "दोपहर", "shaam": "शाम", "sham": "शाम", "raat": "रात"}


def _period(hour24: int) -> str:
    if 4 <= hour24 < 12:
        return "सुबह"
    if 12 <= hour24 < 16:
        return "दोपहर"
    if 16 <= hour24 < 19:
        return "शाम"
    return "रात"


def _say_time(said_period: str | None, hour: int, minute: int, ampm: str | None) -> str | None:
    if minute > 59 or hour > 23:
        return None
    if ampm:
        if hour == 0 or hour > 12:
            return None
        hour24 = hour % 12 + (12 if ampm.lower() == "p" else 0)
    else:
        hour24 = hour
    period = None
    if said_period:
        period = _ROMAN_PERIOD.get(said_period.lower(), said_period)
    elif ampm or hour > 12 or hour == 0:
        period = _period(hour24)
    h = hour24 % 12 or 12
    nxt = h % 12 + 1
    if minute == 0:
        spoken = f"{hindi_number(h)} बजे"
    elif minute == 15:
        spoken = f"सवा {hindi_number(h)} बजे"
    elif minute == 30:
        spoken = {1: "डेढ़ बजे", 2: "ढाई बजे"}.get(h, f"साढ़े {hindi_number(h)} बजे")
    elif minute == 45:
        spoken = f"पौने {hindi_number(nxt)} बजे"
    else:
        spoken = f"{hindi_number(h)} बजकर {hindi_number(minute)} मिनट"
    return f"{period} {spoken}" if period else spoken


def _clock(m: re.Match) -> str:
    said = _say_time(m.group(1), int(m.group(2)), int(m.group(3)), m.group(4))
    return said if said else m.group(0)


def _hour_ampm(m: re.Match) -> str:
    said = _say_time(m.group(1), int(m.group(2)), 0, m.group(3))
    return said if said else m.group(0)


# ── Dates ────────────────────────────────────────────────────────────────────

_NUMERIC_DATE = re.compile(r"(?<![\d/.-])(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})(?![\d/.-])")
_MONTH_AFTER = re.compile(
    r"(?<![\w.])(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b\.?",
    re.IGNORECASE,
)
_MONTH_BEFORE = re.compile(
    r"\b(jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b",
    re.IGNORECASE,
)


def _numeric_date(m: re.Match) -> str:
    day, month, year = int(m.group(1)), int(m.group(2)), m.group(3)
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return m.group(0)
    full_year = int(year) + (2000 if len(year) == 2 else 0)
    return f"{hindi_number(day)} {_MONTHS[month - 1]} {hindi_number(full_year)}"


def _month_after(m: re.Match) -> str:
    day = int(m.group(1))
    if not 1 <= day <= 31:
        return m.group(0)
    return f"{hindi_number(day)} {_MONTHS[_MONTH_ABBR[m.group(2).lower()] - 1]}"


def _month_before(m: re.Match) -> str:
    day = int(m.group(2))
    if not 1 <= day <= 31:
        return m.group(0)
    return f"{hindi_number(day)} {_MONTHS[_MONTH_ABBR[m.group(1).lower()] - 1]}"


# ── Numbers ──────────────────────────────────────────────────────────────────

# "98765 43210", "+91 98765-43210": a phone number, read in digits.
_PHONE = re.compile(r"(?<![\d])(\d{5})[\s-](\d{5})(?![\d])")
# Amount words after which a long number is a quantity, not a code.
_QUANTITY_AFTER = re.compile(
    r"\s*(?:रुपये|रुपए|रुपया|डॉलर|यूरो|पाउंड|लोग|लोगों|rupees?|rs|dollars?|people|users?|"
    r"views?|followers?|km|kg|steps?)(?![\wऀ-ॿ])",
    re.IGNORECASE,
)
_NUMBER = re.compile(
    r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.(\d+))?(?:st|nd|rd|th)?(?![\d])(?![.,]\d)"
)
# Codes are read digit by digit; amounts this long are rare in speech without a unit.
_CODE_MIN_DIGITS = 6


def _number(m: re.Match, text: str) -> str:
    whole, fraction = m.group(1), m.group(2)
    if "," in whole:
        return (
            _decimal(whole.replace(",", ""), fraction)
            if fraction
            else hindi_number(int(whole.replace(",", "")))
        )
    if fraction is not None:
        return _decimal(whole, fraction)
    is_quantity = bool(_QUANTITY_AFTER.match(text, m.end()))
    if (len(whole) > 1 and whole.startswith("0")) or (
        len(whole) >= _CODE_MIN_DIGITS and not is_quantity
    ):
        return digit_by_digit(whole)
    return hindi_number(int(whole))


def speak_numbers_hindi(text: str) -> str:
    """Every number in ``text`` written out as a Hindi speaker would say it."""
    if not text or not re.search(r"[\d०-९]", text):
        return text
    t = text.translate(_DEVANAGARI_DIGITS)
    t = _NUMERIC_DATE.sub(_numeric_date, t)
    t = _CLOCK.sub(_clock, t)
    t = _HOUR_AMPM.sub(_hour_ampm, t)
    t = _MONTH_AFTER.sub(_month_after, t)
    t = _MONTH_BEFORE.sub(_month_before, t)
    t = _PHONE.sub(lambda m: f"{digit_by_digit(m.group(1))}, {digit_by_digit(m.group(2))}", t)
    t = _NUMBER.sub(lambda m: _spaced(_number(m, t), t, m), t)
    return t


def _spaced(words: str, text: str, m: re.Match) -> str:
    """Keep the words apart from letters the number was written against ("4G")."""
    before = " " if m.start() > 0 and text[m.start() - 1].isalpha() else ""
    after = " " if m.end() < len(text) and text[m.end()].isalpha() else ""
    return f"{before}{words}{after}"
