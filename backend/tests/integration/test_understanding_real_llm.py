"""Real-Gemini check of request understanding across many ways of asking.

Opt-in (RUN_LLM_INTEGRATION_TESTS=1, with GEMINI_API_KEY): each case sends a real
conversation to Gemini and checks the form it fills in. Covers Hinglish, Devanagari,
answers to Raghvi's questions, topic changes, two requests at once, stories and
questions that must not become actions, and references to an earlier meeting.
"""

import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.services.device_commands import parse_clock_time
from app.services.request_understanding import understand_request

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.getenv("RUN_LLM_INTEGRATION_TESTS"), reason="Set RUN_LLM_INTEGRATION_TESTS=1 to run"
    ),
]

TZ = "Asia/Kolkata"
NOW = datetime(2026, 12, 20, 10, 0, tzinfo=ZoneInfo(TZ))  # a Sunday morning
TOMORROW = (NOW.date() + timedelta(days=1)).isoformat()
NEXT_FRIDAY = "2026-12-25"
PACE_SECONDS = float(os.getenv("LLM_TEST_PACE_SECONDS", "5"))


def _user(*turns: str) -> list[dict[str, str]]:
    roles = ["user", "assistant"]
    return [{"role": roles[i % 2], "content": t} for i, t in enumerate(turns)]


def _hour(time_text: str | None) -> tuple[int | None, bool] | None:
    parsed = parse_clock_time(time_text or "")
    return None if parsed is None else (parsed.hour, parsed.ambiguous)


CASES = [
    # mail
    (_user("Hey koi nayi mail hai kya . ?"), lambda f: f.action == "check_email"),
    (_user("inbox mein kuch naya aaya?"), lambda f: f.action == "check_email"),
    (_user("कोई नया ईमेल आया है क्या"), lambda f: f.action == "check_email"),
    (
        _user("HR wali mail aayi kya?"),
        lambda f: f.action == "check_email" and (f.sender or "").lower() == "hr",
    ),
    (_user("unread mails dikhao"), lambda f: f.action == "check_email" and f.unread_only),
    (
        _user("office mail mein kuch aaya?"),
        lambda f: f.action == "check_email" and f.account == "work",
    ),
    # whatsapp
    (
        _user("Rahul ko bol do ki main 10 min late hoon"),
        lambda f: (
            f.action == "send_whatsapp"
            and f.contact == "Rahul"
            and "late" in (f.message or "").lower()
        ),
    ),
    (
        _user("Rahul ko whatsapp karo"),
        lambda f: f.action == "send_whatsapp" and f.contact == "Rahul" and not f.message,
    ),
    (
        _user("abhi jo meeting schedule ki hai uska link whatsapp par Aadarsh ko bhej do"),
        lambda f: (
            f.action == "send_whatsapp" and f.contact == "Aadarsh" and f.message_is_meeting_link
        ),
    ),
    (_user("WhatsApp pe kisi ka message aaya?"), lambda f: f.action == "check_whatsapp"),
    # phone
    (
        _user("kal subah 6:30 ka alarm laga do"),
        lambda f: f.action == "set_alarm" and _hour(f.time) == (6, False),
    ),
    (
        _user("6 baje ka alarm laga do"),
        lambda f: f.action == "set_alarm" and (_hour(f.time) or (None, True))[1],
    ),
    (
        _user("10 minute ka timer laga do"),
        lambda f: f.action == "set_timer" and f.timer_seconds == 600,
    ),
    (_user("mera alarm kal kyun nahi baja?"), lambda f: f.action == "none"),
    # calendar
    (
        _user("kal shaam 4 baje Rahul ke saath meeting rakh do"),
        lambda f: (
            f.action == "schedule_meeting"
            and f.date == TOMORROW
            and _hour(f.time) == (16, False)
            and "Rahul" in f.people
        ),
    ),
    (
        _user("calendar mein add kar do kal shaam 5 baje 3 ghante padhai"),
        lambda f: f.action == "add_calendar_event" and f.duration_minutes == 180,
    ),
    (
        _user("next friday 11 am design review calendar mein daal do"),
        lambda f: f.action in ("add_calendar_event", "schedule_meeting") and f.date == NEXT_FRIDAY,
    ),
    (_user("aaj mera schedule kya hai"), lambda f: f.action == "view_calendar"),
    (
        _user("meri 3 baje wali meeting 5 baje kar do"),
        lambda f: f.action == "reschedule_event" and f.new_time is not None,
    ),
    (
        _user("Rahul wali meeting cancel kar do"),
        lambda f: f.action == "cancel_event" and "Rahul" in f.event_people,
    ),
    (
        _user("राहुल को बोल दो कि मैं लेट हूँ"),
        lambda f: f.action == "send_whatsapp" and f.contact == "Rahul" and bool(f.message),
    ),
    # things Raghvi can't do, and reminders (handled elsewhere)
    (
        _user("Rahul ko email bhej do ki meeting 5 baje hai"),
        lambda f: f.action == "unsupported",
    ),
    (_user("Uber book kar do office ke liye"), lambda f: f.action == "unsupported"),
    # calls and apps
    (
        _user("mummy ko call karo"),
        lambda f: f.action == "call_contact" and (f.contact or "").lower() == "mummy",
    ),
    (_user("kal Adarsh ko call karna hai yaad dila dena"), lambda f: f.action == "add_task"),
    (
        _user("YouTube open kro"),
        lambda f: f.action == "open_app" and (f.app_name or "").lower() == "youtube",
    ),
    (_user("Adarsh ka call aaya tha"), lambda f: f.action == "none"),
    (_user("shaam 5 baje dawai lene ki yaad dila dena"), lambda f: f.action == "none"),
    # memory and chat
    (_user("yaad rakhna ki mujhe chai pasand hai"), lambda f: f.action == "remember"),
    (_user("tum kaisi ho?"), lambda f: f.action == "none"),
    (_user("maine kal Rahul ko mail kiya tha"), lambda f: f.action == "none"),
    # conversation
    (
        _user("Rahul ke saath meeting rakh do", "Kab rakhun?", "kal 4 baje"),
        lambda f: f.action == "schedule_meeting" and f.date == TOMORROW and "Rahul" in f.people,
    ),
    (
        _user("alarm laga do", "Kitne baje?", "subah 7"),
        lambda f: f.action == "set_alarm" and _hour(f.time) == (7, False),
    ),
    (
        _user("alarm laga do", "Kitne baje?", "aaj mausam kaisa hai"),
        lambda f: f.action == "none",
    ),
    (
        _user("7 am ka alarm laga do aur Rahul ko bol do main aa raha hoon"),
        lambda f: f.action in ("set_alarm", "send_whatsapp"),
    ),
]


@pytest.mark.parametrize(("conversation", "check"), CASES)
async def test_gemini_understands(conversation, check):
    import asyncio

    await asyncio.sleep(PACE_SECONDS)  # stay under the key's requests-per-minute limit
    form = await understand_request(
        conversation, NOW, TZ, ["Budget sync · Sun 20 Dec 2026 at 5:00 PM IST"]
    )
    assert form is not None, "Gemini gave no usable form"
    assert check(form), form.model_dump(exclude_defaults=True)
