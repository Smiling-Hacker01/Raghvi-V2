"""Regression tests for speaking symbols naturally in TTS text (Module 4).

Every case asserts what the voice will actually say. The display text is never touched by
this normalizer — chat shows ``chat_text``; only ``voice_text`` reaches these functions.
"""

import pytest

from app.services.voice.symbol_speech import speak_symbols, strip_leftover_symbols
from app.services.voice.text_normalizer import clean_text_for_speech

SPOKEN_SYMBOLS = set("*_~|\\^#=+<>{}[]()@%$€£₹°•")


def say(text: str, is_hindi: bool = False) -> str:
    return clean_text_for_speech(text, is_hindi=is_hindi)


# --- Emails & URLs ---------------------------------------------------------------------


def test_email_is_spoken_in_full():
    assert say("Mail rahul@example.com today.") == "Mail rahul at example dot com today."


def test_email_local_part_symbols_are_spoken():
    assert say("rahul.k_99@mail.co.in") == "rahul dot k underscore 99 at mail dot co dot in"


def test_email_in_hindi_mode_uses_devanagari_symbol_words():
    assert say("मेल करो rahul@example.com पर", is_hindi=True) == (
        "मेल करो rahul एट example डॉट com पर"
    )


def test_url_speaks_the_site_not_the_path():
    out = say("Read https://www.example.com/docs/setup?ref=chat#top first.")
    assert out == "Read example dot com first."


def test_url_is_no_longer_silently_deleted():
    # Old behaviour removed the URL entirely, leaving "Visit for details."
    assert say("Visit http://openai.com for details") == "Visit openai dot com for details"


def test_bare_domain_is_spoken():
    assert say("Check google.com or example.co.in") == (
        "Check google dot com or example dot co dot in"
    )


def test_sentence_period_after_domain_is_kept():
    assert say("Go to example.com. Then sign in.") == "Go to example dot com. Then sign in."


def test_markdown_link_keeps_anchor_text():
    assert say("See [the docs](https://example.com/docs).") == "See the docs."


# --- Mentions, tags, programming -------------------------------------------------------


def test_mention_and_hashtags():
    assert say("Ping @dev_team about #42 and #release") == (
        "Ping at dev team about number 42 and hashtag release"
    )


def test_markdown_header_is_not_a_hashtag():
    assert say("# Summary\nAll good") == "Summary. All good"


def test_programming_language_names():
    assert say("I know C++, C# and F#.") == "I know C plus plus, C sharp and F sharp."


def test_file_names_and_snake_case():
    assert say("Open main.py and set max_retry_count in config.json") == (
        "Open main dot py and set max retry count in config dot json"
    )


def test_markdown_emphasis_with_underscores_still_stripped():
    assert say("This is _really_ **important**") == "This is really important"


# --- Currency, percent, units ----------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "spoken"),
    [
        ("It costs $500.", "It costs 500 dollars."),
        ("It costs $4.99 only", "It costs 4.99 dollars only"),
        ("Budget ₹1,50,000", "Budget 1,50,000 rupees"),
        ("Pay Rs. 200 now", "Pay 200 rupees now"),
        ("Pay Rs 200 now", "Pay 200 rupees now"),
        ("Salary INR 12 lakh", "Salary 12 lakh rupees"),
        ("Raised $5M", "Raised 5 million dollars"),
        ("Only $5k left", "Only 5 thousand dollars left"),
        ("€20 or £15", "20 euros or 15 pounds"),
        ("Pay ₹500, then $20, done", "Pay 500 rupees, then 20 dollars, done"),
    ],
)
def test_currency_is_spoken_with_unit_after_amount(raw, spoken):
    assert say(raw) == spoken


def test_currency_in_hindi_mode():
    assert say("इसकी कीमत ₹500 है", is_hindi=True) == "इसकी कीमत पाँच सौ रुपये है"
    assert say("Total $20 hai", is_hindi=True) == "Total बीस डॉलर hai"


def test_percentages():
    assert say("Battery at 50% and 7.5 % tax") == "Battery at 50 percent and 7.5 percent tax"
    assert say("50% discount", is_hindi=True) == "पचास परसेंट discount"


def test_temperature():
    assert say("It is 25°C, ~77°F") == "It is 25 degree Celsius, about 77 degree Fahrenheit"


# --- Ampersands, maths, ranges ---------------------------------------------------------


def test_ampersand():
    assert say("Tom & Jerry, R&D and Q&A") == "Tom and Jerry, R and D and Q and A"
    assert say("Ram & Shyam", is_hindi=True) == "Ram और Shyam"


def test_html_entities_are_decoded_then_spoken():
    assert say("Salt &amp; pepper costs &#36;3") == "Salt and pepper costs 3 dollars"


@pytest.mark.parametrize(
    ("raw", "spoken"),
    [
        ("2 + 2 = 4", "2 plus 2 equals 4"),
        ("10 - 3 = 7", "10 minus 3 equals 7"),
        ("3*4 = 12", "3 times 4 equals 12"),
        ("6 ÷ 2 = 3", "6 divided by 2 equals 3"),
        ("2^10 = 1024", "2 to the power 10 equals 1024"),
        ("5 < 10 and 20 > 3", "5 less than 10 and 20 greater than 3"),
        ("x = y + 1", "x equals y plus 1"),
        ("Call +91 98765 43210", "Call plus 91 98765 43210"),
    ],
)
def test_simple_maths(raw, spoken):
    assert say(raw) == spoken


def test_maths_in_hindi_mode():
    assert say("2 + 2 = 4", is_hindi=True) == "दो प्लस दो बराबर चार"


def test_ranges_dates_and_times():
    assert say("Takes 3-4 days") == "Takes 3 to 4 days"
    assert say("Takes 3-4 din", is_hindi=True) == "Takes तीन से चार din"
    assert say("Open 24/7") == "Open 24 by 7"
    # In English, ISO dates, phone numbers and clock times are left for the voice to read.
    assert say("On 2026-12-19 at 10:30 AM") == "On 2026-12-19 at 10:30 AM"
    assert say("Call 98765-43210") == "Call 98765-43210"


def test_word_slashes_and_dashes_become_pauses():
    assert say("Answer yes/no — quickly → done") == "Answer yes no, quickly, done"


# --- Emoji, brackets, unicode, mixed --------------------------------------------------


def test_emoji_and_brackets_never_spoken():
    assert say("Great job! 🎉 (really) [seriously] {ok}") == "Great job! really seriously ok"


def test_box_drawing_and_stray_symbols_removed():
    assert say("│ Item ─ value | next • end") == "Item value next end"


def test_tag_like_text_still_removed():
    assert say("<voice_text>Hello <b>there</b>!</voice_text>") == "Hello there!"


def test_hinglish_reply_with_many_symbols():
    raw = (
        "Haan ji! 😊 Aapka meeting @ 4 PM hai, link https://meet.google.com/abc-defg-hij "
        "par milega. Budget ₹2,000 (approx 20% kam) & email boss@company.in pe bhejo."
    )
    out = say(raw, is_hindi=True)
    assert out == (
        "Haan ji! Aapka meeting एट शाम चार बजे hai, link meet डॉट google डॉट com par milega. "
        "Budget दो हज़ार रुपये approx बीस परसेंट kam और email boss एट company डॉट in pe bhejo."
    )


def test_long_multi_symbol_message_has_no_spoken_symbols_left():
    raw = (
        "## Plan\n"
        "1. **Deploy** v2 to https://api.example.com/v2 (100% traffic)\n"
        "2. Email ops@example.com & dev@example.com\n"
        "- Cost: $1,200/month ≈ ₹1 lakh\n"
        "- Check `config.yaml` and C++ module #7\n"
        "> Note: 2 + 2 = 4 😅"
    )
    out = say(raw)
    assert not SPOKEN_SYMBOLS & set(out), out
    for phrase in [
        "api dot example dot com",
        "100 percent traffic",
        "ops at example dot com and dev at example dot com",
        "1,200 dollars",
        "about 1 lakh rupees",
        "config dot yaml",
        "C plus plus module number 7",
        "2 plus 2 equals 4",
    ]:
        assert phrase in out, (phrase, out)


# --- Contract guarantees ---------------------------------------------------------------

IDEMPOTENCE_SAMPLES = [
    "Mail rahul.k_99@example.com or visit https://www.google.com/search?q=1 now.",
    "Price is $5k, ₹1,500 and Rs. 200 — 50% off!",
    "C++ & C# are fine; R&D ok. #3 @raghvi_bot #python",
    "2 + 2 = 4, 10 - 3 = 7, 5 < 10, 24/7, 3-4 days",
    "Open main.py and config.json; snake_case_var. **Bold** and _italic_.",
    "Temp ~25°C (feels like 27°C) → nice 😊",
    "Hey Raghvi, AI e.g. Node.js, i.e. fast, etc.",
    "राघवी बोलो: ₹500 का 10% कितना है? 😊",
]


@pytest.mark.parametrize("raw", IDEMPOTENCE_SAMPLES)
@pytest.mark.parametrize("is_hindi", [False, True])
def test_normalization_is_idempotent(raw, is_hindi):
    # Speech text passes through more than one layer (route + provider) — a second pass
    # must not change what the user hears.
    once = say(raw, is_hindi=is_hindi)
    assert say(once, is_hindi=is_hindi) == once


@pytest.mark.parametrize("raw", IDEMPOTENCE_SAMPLES)
def test_no_new_sentence_breaks_inside_symbols(raw):
    # Rewriting symbols must not introduce extra full stops (they become pauses/sentences).
    spoken = speak_symbols(raw)
    assert spoken.count(".") <= raw.count(".")


@pytest.mark.parametrize(
    "raw", ["Hello there", "नमस्ते", "$5", "50%", "a@b.com", "#1", "C++", "R&D", "2+2"]
)
def test_meaningful_input_never_becomes_empty(raw):
    assert say(raw).strip()


def test_pure_symbols_and_emoji_become_empty_for_caller_fallback():
    # Callers substitute a short spoken fallback when nothing speakable remains.
    assert say("😊🎉 *** |||") == ""
    assert say("") == ""


def test_plain_text_passes_through_unchanged():
    text = "Aaj mausam accha hai, chalo bahar chalte hain."
    assert say(text) == text
    assert speak_symbols(text) == text
    assert strip_leftover_symbols(text) == text


# --- Numbers in the Hindi voice --------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "spoken"),
    [
        ("मीटिंग 4:30 PM पर है", "मीटिंग शाम साढ़े चार बजे पर है"),
        ("कल सुबह 7:15 बजे", "कल सुबह सवा सात बजे"),
        ("शाम 6:45 पे मिलते हैं", "शाम पौने सात बजे पे मिलते हैं"),
        ("अलार्म 7 am का", "अलार्म सुबह सात बजे का"),
        ("10:07 baje", "दस बजकर सात मिनट"),
        ("17:00", "शाम पाँच बजे"),
        ("00:30", "रात साढ़े बारह बजे"),
        ("₹1,50,000 मिले", "एक लाख पचास हज़ार रुपये मिले"),
        ("150000 रुपये", "एक लाख पचास हज़ार रुपये"),
        ("1500 रुपये", "पंद्रह सौ रुपये"),
        ("2.5 घंटे", "ढाई घंटे"),
        ("1.5 लाख", "डेढ़ लाख"),
        ("4.5 km", "साढ़े चार km"),
        ("3.14", "तीन दशमलव एक चार"),
        ("Number 98765 43210 hai", "Number नौ आठ सात छह पाँच, चार तीन दो एक शून्य hai"),
        ("OTP 482913 hai", "OTP चार आठ दो नौ एक तीन hai"),
        ("20/12/2026 को", "बीस दिसंबर दो हज़ार छब्बीस को"),
        ("5 Dec ko", "पाँच दिसंबर ko"),
        ("Dec 25th", "पच्चीस दिसंबर"),
        ("साल 2026 में", "साल दो हज़ार छब्बीस में"),
        ("1999 में", "उन्नीस सौ निन्यानवे में"),
        ("२० लोग", "बीस लोग"),
        ("5GB data", "पाँच GB data"),
        ("3 mails", "तीन mails"),
    ],
)
def test_hindi_voice_says_numbers_in_words(raw, spoken):
    assert say(raw, is_hindi=True) == spoken


@pytest.mark.parametrize(
    ("n", "words"),
    [
        (0, "शून्य"),
        (11, "ग्यारह"),
        (99, "निन्यानवे"),
        (100, "एक सौ"),
        (1000, "एक हज़ार"),
        (2026, "दो हज़ार छब्बीस"),
        (100000, "एक लाख"),
        (12345678, "एक करोड़ तेईस लाख पैंतालीस हज़ार छह सौ अठहत्तर"),
    ],
)
def test_indian_number_words(n, words):
    from app.services.voice.number_speech import hindi_number

    assert hindi_number(n) == words


def test_english_voice_keeps_digits():
    assert say("Meeting at 4:30 PM for 1,500 dollars") == "Meeting at 4:30 PM for 1,500 dollars"
