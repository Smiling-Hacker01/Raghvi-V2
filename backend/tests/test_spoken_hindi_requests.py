"""Requests spoken in Hindi: Android writes them in Devanagari, Gemini may answer in Latin
letters, and Raghvi must still draft exactly what the user said, find the person they
named, never claim a draft that wasn't made, and say her own name as "Raagh-vee"."""

import pytest

from app.services.command_text import sound_key, transliterate_name
from app.services.turn_requests import grounded
from app.services.voice.text_normalizer import clean_text_for_speech, say_own_name
from app.services.whatsapp_commands import parse_whatsapp_command

# --- one word, either script ----------------------------------------------------------


@pytest.mark.parametrize(
    ("hindi", "latin"),
    [
        ("चुटिया", "chutiya"),
        ("वह", "woh"),
        ("है", "hai"),
        ("मैं", "main"),
        ("नहीं", "nahi"),
        ("हूँ", "hoon"),
        ("लेट", "late"),
        ("अच्छा", "accha"),
        ("ज़रूर", "zaroor"),
        ("साहिल", "Sahil"),
    ],
)
def test_a_word_sounds_the_same_in_both_scripts(hindi, latin):
    assert sound_key(hindi) == sound_key(latin) != ""


def test_different_words_sound_different():
    assert sound_key("पार्टी") != sound_key("late")
    assert sound_key("aa") == ""


@pytest.mark.parametrize(
    ("hindi", "name"),
    [
        ("साहिल", "Sahil"),
        ("राहुल", "Rahul"),
        ("प्रिया", "Priya"),
        ("विशाल", "Vishal"),
        ("अमित", "Amit"),
        ("नेहा", "Neha"),
        ("संजय", "Sanjay"),
        ("ज़ैनब", "Zainab"),
        ("\u095bैनब", "Zainab"),  # the same letter as one character
        ("Rahul", "Rahul"),
    ],
)
def test_hindi_names_are_written_as_a_phone_saves_them(hindi, name):
    assert transliterate_name(hindi) == name


# --- the draft is the user's own words, whatever the script ---------------------------


@pytest.mark.parametrize(
    ("message", "said", "ok"),
    [
        # Said in Devanagari, written back by Gemini in Latin letters: still theirs.
        ("Woh chutiya hai", "नहीं मुझे यही लिखना है उसको व्हाट्सएप पर मैसेज वह चुटिया है", True),
        ("Main ghar pahunch gaya", "राहुल को बोल दो कि मैं घर पहुंच गया", True),
        ("मैं लेट हूँ", "Rahul ko bol do ki main late hoon", True),
        # Words the user never said are still refused, in either script.
        ("Kal party hai, zaroor aana!", "राहुल को मैसेज करो", False),
        ("कल पार्टी है ज़रूर आना", "Rahul ko message karo", False),
    ],
)
def test_message_in_the_other_script_is_still_the_users_words(message, said, ok):
    assert grounded(message, [said]) is ok


# --- the pattern parsers, used when Gemini can't be reached ----------------------------


@pytest.mark.parametrize(
    ("text", "contact", "message"),
    [
        ("साहिल को व्हाट्सएप पर बोल दो कि मैं लेट हूँ", "Sahil", "मैं लेट हूँ"),
        ("राहुल को मैसेज भेज दो कि मैं घर पहुंच गया", "Rahul", "मैं घर पहुंच गया"),
        ("प्रिया को व्हाट्सएप कर दो कि कल मिलते हैं व्हाट्सएप पर भेज दो", "Priya", "कल मिलते हैं"),
        ("Sahil ko message kar do ki main late hoon", "Sahil", "Main late hoon"),
    ],
)
def test_hindi_send_requests_name_the_person_and_keep_their_words(text, contact, message):
    c = parse_whatsapp_command(text)
    assert c is not None
    assert (c.kind, c.contact, c.message) == ("send", contact, message)


def test_hindi_send_without_words_asks_what_to_say():
    c = parse_whatsapp_command("साहिल को दोबारा से मैसेज कर दो")
    assert c is not None
    assert (c.kind, c.contact) == ("needs_detail", "Sahil")
    assert "Do not suggest or write one" in c.question


@pytest.mark.parametrize(
    ("text", "contact"),
    [
        ("प्रिया का मैसेज आया क्या?", "Priya"),
        ("व्हाट्सएप पर कोई नया मैसेज आया?", None),
        ("whatsapp par koi naya message aaya?", None),
        ("whatsapp pe koi message aaya kya", None),
    ],
)
def test_asking_about_messages_is_a_check_not_a_send(text, contact):
    c = parse_whatsapp_command(text)
    assert c is not None
    assert (c.kind, c.contact) == ("check", contact)


@pytest.mark.parametrize("text", ["मेरा मैसेज लंबा है", "दोबारा से बात करते हैं"])
def test_hindi_chat_is_not_a_command(text):
    assert parse_whatsapp_command(text) is None


# --- never claim a card that isn't there ----------------------------------------------


@pytest.mark.asyncio
async def test_prompt_forbids_claiming_a_draft_without_one():
    from app.services.ai.prompt import build_system_prompt

    prompt = await build_system_prompt()
    assert "A WhatsApp card is on their screen ONLY when this turn has a" in prompt
    assert '"screen par aa gaya"' in prompt


# --- her own name ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "hindi", "english"),
    [
        ("I'm Raghavi!", "I'm राघवी!", "I'm Raaghvi!"),
        ("Main Raghvi hoon", "Main राघवी hoon", "Main Raaghvi hoon"),
        ("मैं रघवी हूँ", "मैं राघवी हूँ", "मैं Raaghvi हूँ"),
        ("RAGHVI", "राघवी", "Raaghvi"),
        ("Raghavendra", "Raghavendra", "Raghavendra"),
    ],
)
def test_own_name_is_said_raagh_vee_however_it_is_written(text, hindi, english):
    assert say_own_name(text, is_hindi=True) == hindi
    assert say_own_name(text, is_hindi=False) == english


def test_name_story_is_spoken_with_the_right_name():
    spoken = clean_text_for_speech(
        "Mere naam ki kahani: Raghavi is the feminine form of Raghavendra.", is_hindi=True
    )
    assert "राघवी" in spoken
    assert "Raghavi" not in spoken
    assert "Raghavendra" in spoken
