"""Speak symbols the way a person would, instead of letting the TTS skip or garble them.

Neural voices either drop symbols silently ("$500" -> "500"), read them literally
("at-sign"), or stumble on them. This module rewrites the symbol-bearing tokens that
show up in assistant replies — URLs, emails, @mentions, #tags, currency, percentages,
ampersands, simple maths, C++/C#, file names, snake_case — into spoken words.

Rules:
- Context-aware: a symbol is only rewritten when its neighbours make the meaning clear
  (``+`` between numbers is "plus"; ``*`` around words is markdown emphasis, not maths).
- Idempotent: the output contains none of the symbols it rewrites, so running it twice
  gives the same text (speech text is normalized in more than one layer).
- Adds no sentence terminators: "example.com" becomes "example dot com", not a new
  sentence, so downstream sentence splitting is unaffected.
- Hindi mode (``is_hindi``) speaks symbol words in Devanagari for the hi-IN voice while
  keeping Latin names (domains, handles) as they are.
"""

import re

# Spoken words for symbols, per mode.
_WORDS_EN = {
    "at": "at",
    "dot": "dot",
    "underscore": "underscore",
    "dash": "dash",
    "plus": "plus",
    "and": "and",
    "percent": "percent",
    "number": "number",
    "hashtag": "hashtag",
    "equals": "equals",
    "times": "times",
    "divided_by": "divided by",
    "power": "to the power",
    "minus": "minus",
    "to": "to",
    "by": "by",
    "about": "about",
    "less_than": "less than",
    "greater_than": "greater than",
    "at_most": "at most",
    "at_least": "at least",
    "not_equal": "not equal to",
    "degree": "degree",
    "celsius": "Celsius",
    "fahrenheit": "Fahrenheit",
    "dollars": "dollars",
    "rupees": "rupees",
    "euros": "euros",
    "pounds": "pounds",
    "thousand": "thousand",
    "lakh": "lakh",
    "crore": "crore",
    "million": "million",
    "billion": "billion",
}

_WORDS_HI = {
    **_WORDS_EN,
    "at": "एट",
    "dot": "डॉट",
    "underscore": "अंडरस्कोर",
    "dash": "डैश",
    "plus": "प्लस",
    "and": "और",
    "percent": "परसेंट",
    "number": "नंबर",
    "hashtag": "हैशटैग",
    "equals": "बराबर",
    "times": "गुणा",
    "divided_by": "भाग",
    "power": "की पावर",
    "minus": "माइनस",
    "to": "से",
    "by": "बाय",
    "about": "लगभग",
    # Comparisons keep the English words: Hindi puts "से कम" after both operands, which a
    # left-to-right rewrite cannot do, and "5 less than 10" is natural Hinglish anyway.
    "degree": "डिग्री",
    "celsius": "सेल्सियस",
    "fahrenheit": "फ़ारेनहाइट",
    "dollars": "डॉलर",
    "rupees": "रुपये",
    "euros": "यूरो",
    "pounds": "पाउंड",
    "thousand": "हज़ार",
    "lakh": "लाख",
    "crore": "करोड़",
    "million": "मिलियन",
    "billion": "बिलियन",
}

# Top-level domains we are confident about. Lower-case only, so "A.I." never matches.
_TLDS = "com|in|org|net|io|ai|co|dev|app|edu|gov|info|xyz|tech|uk|online|site|store|cloud|live"
# File extensions people actually mention in chat.
_EXTENSIONS = (
    "py|js|ts|tsx|jsx|json|kt|kts|java|txt|md|html|css|pdf|csv|apk|yml|yaml|sh|xml|"
    "sql|png|jpg|jpeg|gif|mp3|mp4|wav|zip|docx|xlsx|pptx|log|toml|ini|env"
)

_URL = re.compile(r"\b(?:https?://|www\.)[^\s<>()\[\]]+", re.IGNORECASE)
_EMAIL = re.compile(r"(?<![\w.+-])([\w.+-]+)@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)\b")
_BARE_DOMAIN = re.compile(
    rf"(?<![\w@/.-])((?:[A-Za-z0-9-]+\.)+(?:{_TLDS}))(?![\w-])(/[^\s<>()\[\]]*)?"
)
_FILE_NAME = re.compile(rf"(?<![\w.])([A-Za-z0-9][\w-]*)\.({_EXTENSIONS})\b")
_MENTION = re.compile(r"(?<![\w])@([A-Za-z0-9_][\w.]*[A-Za-z0-9_]|[A-Za-z0-9_])")
_HASH_NUMBER = re.compile(r"(?<![\w&])#(\d+)")
_HASHTAG = re.compile(r"(?<![\w&])#([A-Za-z][\w]*)")
_SNAKE = re.compile(r"(?<=[A-Za-z0-9])_+(?=[A-Za-z0-9])")

_NUMBER = r"(\d(?:[\d,]*\d)?(?:\.\d+)?)"  # never ends on a comma: "₹500, then"
_MAGNITUDE = r"(?:\s?(k|K|thousand|lakhs?|lacs?|crores?|cr|Cr|M|mn|million|B|bn|billion)\b)?"
_CURRENCY_PREFIX = re.compile(
    r"(?:(US\$|\$)|(₹|\bRs\.?|\bINR)|(€|\bEUR)|(£|\bGBP))\s?" + _NUMBER + _MAGNITUDE
)
_MAGNITUDE_KEY = {
    "k": "thousand",
    "thousand": "thousand",
    "lakh": "lakh",
    "lakhs": "lakh",
    "lac": "lakh",
    "lacs": "lakh",
    "crore": "crore",
    "crores": "crore",
    "cr": "crore",
    "m": "million",
    "mn": "million",
    "million": "million",
    "b": "billion",
    "bn": "billion",
    "billion": "billion",
}


def _domain_words(domain: str, w: dict[str, str]) -> str:
    domain = re.sub(r"^www\.", "", domain, flags=re.IGNORECASE)
    parts = [p for p in domain.split(".") if p]
    return f" {w['dot']} ".join(parts)


def _local_part_words(local: str, w: dict[str, str]) -> str:
    spoken = local.replace(".", f" {w['dot']} ")
    spoken = spoken.replace("_", f" {w['underscore']} ")
    spoken = spoken.replace("-", f" {w['dash']} ")
    spoken = spoken.replace("+", f" {w['plus']} ")
    return re.sub(r"\s+", " ", spoken).strip()


def speak_symbols(text: str, is_hindi: bool = False) -> str:
    """Rewrite symbol-bearing tokens in ``text`` into spoken words."""
    if not text:
        return ""
    w = _WORDS_HI if is_hindi else _WORDS_EN
    t = text

    # --- Web addresses: speak the site, never read out a path or query string. ---
    def _url(m: re.Match) -> str:
        host = re.sub(r"^(?:https?://)", "", m.group(0), flags=re.IGNORECASE)
        host = re.split(r"[/?#:]", host, maxsplit=1)[0].rstrip(".,;!")
        return f" {_domain_words(host, w)} " if host else " "

    t = _URL.sub(_url, t)
    t = _EMAIL.sub(
        lambda m: f" {_local_part_words(m.group(1), w)} {w['at']} {_domain_words(m.group(2), w)} ",
        t,
    )
    t = _BARE_DOMAIN.sub(lambda m: f" {_domain_words(m.group(1), w)} ", t)
    t = _FILE_NAME.sub(lambda m: f"{m.group(1)} {w['dot']} {m.group(2)}", t)

    # --- Programming names. ---
    t = re.sub(r"\b([Cc])\+\+", lambda m: f"{m.group(1)} {w['plus']} {w['plus']}", t)
    t = re.sub(r"\b([CFcf])#(?!\w)", lambda m: f"{m.group(1).upper()} sharp", t)
    t = re.sub(r"(?<![\w.])\.NET\b", f"{w['dot']} NET", t)
    t = _SNAKE.sub(" ", t)

    # --- Handles and tags. ---
    t = _MENTION.sub(lambda m: f"{w['at']} {m.group(1)}", t)
    t = re.sub(r"(?<!\S)@(?!\S)", w["at"], t)  # "meeting @ 4 PM"
    t = _HASH_NUMBER.sub(lambda m: f"{w['number']} {m.group(1)}", t)
    t = _HASHTAG.sub(lambda m: f"{w['hashtag']} {m.group(1)}", t)

    # --- Money: "$5k" -> "5 thousand dollars"; the digits stay digits. ---
    def _money(m: re.Match) -> str:
        unit = (
            "dollars"
            if m.group(1)
            else "rupees"
            if m.group(2)
            else "euros"
            if m.group(3)
            else "pounds"
        )
        amount = m.group(5)
        magnitude = m.group(6)
        spoken = amount
        if magnitude:
            spoken += " " + w[_MAGNITUDE_KEY[magnitude.lower()]]
        return f"{spoken} {w[unit]}"

    t = _CURRENCY_PREFIX.sub(_money, t)

    # --- Percent, degrees. ---
    t = re.sub(r"(\d)\s?%", lambda m: f"{m.group(1)} {w['percent']}", t)
    t = re.sub(r"(\d)\s?°\s?C\b", lambda m: f"{m.group(1)} {w['degree']} {w['celsius']}", t)
    t = re.sub(r"(\d)\s?°\s?F\b", lambda m: f"{m.group(1)} {w['degree']} {w['fahrenheit']}", t)
    t = re.sub(r"(\d)\s?°", lambda m: f"{m.group(1)} {w['degree']}", t)

    # --- Ampersand: "R&D" reads as "R and D" in any language; prose uses the mode word. ---
    t = re.sub(r"\b([A-Z])\s?&\s?([A-Z])\b", r"\1 and \2", t)
    t = re.sub(r"\s*&\s*", f" {w['and']} ", t)

    # --- Simple maths, only between numbers so markdown and prose are untouched. ---
    t = re.sub(r"\b24\s?/\s?7\b", f"24 {w['by']} 7", t)
    t = re.sub(r"(?<=\d)\s*\+\s*(?=\d)", f" {w['plus']} ", t)
    t = re.sub(r"(?<![\w+])\+(?=\d)", f"{w['plus']} ", t)  # +91 …, +5
    # A hyphen inside an equation is subtraction; between bare numbers it is a range.
    t = re.sub(r"(?<=\d)\s*[-−]\s*(?=\d[\d.]*\s*=)", f" {w['minus']} ", t)
    t = re.sub(r"(?<=\d)\s*=\s*(?=-?\d)", f" {w['equals']} ", t)
    t = re.sub(r"(?<=\d)\s*[×*]\s*(?=\d)", f" {w['times']} ", t)
    t = re.sub(r"(?<=\d)\s*÷\s*(?=\d)", f" {w['divided_by']} ", t)
    t = re.sub(r"(?<=\d)\s*\^\s*(?=\d)", f" {w['power']} ", t)
    t = re.sub(r"(?<=\d)\s*−\s*(?=\d)", f" {w['minus']} ", t)
    t = re.sub(r"(?<![\d\-–])(\d{1,3})\s?[–-]\s?(\d{1,3})(?![\d\-–])", rf"\1 {w['to']} \2", t)
    t = re.sub(r"(?<=\d)\s*≤\s*(?=\d)", f" {w['at_most']} ", t)
    t = re.sub(r"(?<=\d)\s*≥\s*(?=\d)", f" {w['at_least']} ", t)
    t = re.sub(r"(?<=\d)\s*≠\s*(?=\d)", f" {w['not_equal']} ", t)
    t = re.sub(r"(?<=\d)\s+<\s+(?=\d)", f" {w['less_than']} ", t)
    t = re.sub(r"(?<=\d)\s+>\s+(?=\d)", f" {w['greater_than']} ", t)
    t = re.sub(r"(?:~|≈)\s?(?=\d)", f"{w['about']} ", t)
    # Spaced operators between words ("x = y", "a + b") are still read as maths.
    t = re.sub(r"(?<=\w)\s+=\s+(?=\w)", f" {w['equals']} ", t)
    t = re.sub(r"(?<=\w)\s+\+\s+(?=\w)", f" {w['plus']} ", t)

    # --- Slashes between words ("yes/no", "and/or") are read as a short pause. ---
    t = re.sub(r"(?<=[^\W\d_])\s*/\s*(?=[^\W\d_])", " ", t)

    # --- Dashes and arrows become pauses rather than being read or dropped mid-word. ---
    t = re.sub(r"\s*[—–]\s*", ", ", t)
    t = re.sub(r"\s*[→⇒⟶➜➔]\s*", ", ", t)
    return t


# Symbols with no spoken meaning left after ``speak_symbols``: removed so the TTS never
# reads them literally ("asterisk", "pipe") or stalls on them.
_LEFTOVER_SYMBOLS = re.compile(r"[*_~|\\^#=+<>{}\[\]()@%$€£₹°•¦§¶†‡«»─-╿]")


def strip_leftover_symbols(text: str) -> str:
    """Remove symbols that survived normalization and carry no meaning when spoken."""
    return _LEFTOVER_SYMBOLS.sub(" ", text)
