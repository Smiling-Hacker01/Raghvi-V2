"""Calls and opening apps: recognised here, carried out on the phone."""

from unittest.mock import AsyncMock

import pytest

import app.services.request_understanding as understanding
from app.services.phone_commands import call_command, open_app_command, parse_phone_command
from app.services.request_understanding import UnderstoodRequest
from app.services.turn_requests import carry_out, from_understanding, understand_turn


@pytest.mark.parametrize(
    ("text", "params"),
    [
        ("Adarsh ko call krna", {"contact": "Adarsh"}),
        ("Adarsh ko call karo jara", {"contact": "Adarsh"}),
        ("mummy ko phone lagao", {"contact": "mummy"}),
        ("meri mummy ko call kar do", {"contact": "mummy"}),
        ("call karo Adarsh ko", {"contact": "Adarsh"}),
        ("call mom", {"contact": "mom"}),
        ("can you call Rahul Sharma please", {"contact": "Rahul Sharma"}),
        ("call back Rahul", {"contact": "Rahul"}),
        ("Raghvi, call the doctor", {"contact": "doctor"}),
        ("9876543210 pe call lagao", {"number": "9876543210"}),
        ("dial +91 98765 43210", {"number": "+919876543210"}),
        ("Adarsh ko whatsapp call karo", {"contact": "Adarsh", "via": "whatsapp"}),
        ("call Sahil on WhatsApp", {"contact": "Sahil", "via": "whatsapp"}),
        ("अदर्श को कॉल करो", {"contact": "अदर्श"}),
    ],
)
def test_calls_are_recognised(text, params):
    cmd = parse_phone_command(text)
    assert cmd is not None and cmd.kind == "call_contact"
    assert cmd.parameters == params


@pytest.mark.parametrize(
    "text",
    [
        "kal Adarsh ko call karna hai",  # later: a task
        "Rahul ko 5 baje call karna",
        "remind me to call mom",
        "Sahil ko call karna yaad dilana",
        "Adarsh ka call aaya tha",  # talking about a call
        "maine Adarsh ko call kiya",
        "call it a day",
        "call me Raj",
        "call off the meeting",
        "what do you call this",
        "reschedule my call with Adarsh",
        "",
    ],
)
def test_not_a_call_now(text):
    cmd = parse_phone_command(text)
    assert cmd is None or cmd.kind != "call_contact"


def test_a_call_with_no_one_named_asks_who():
    for text in ("call karo", "call lagao jara"):
        cmd = parse_phone_command(text)
        assert cmd.kind == "needs_detail" and "who to call" in cmd.question
        assert cmd.action_dict() is None


@pytest.mark.parametrize(
    ("text", "app"),
    [
        ("Raghvi whatsapp open Krna jara", "whatsapp"),
        ("YouTube open kro", "YouTube"),
        ("whatsapp kholo", "whatsapp"),
        ("Instagram app open kar do", "Instagram"),
        ("open YouTube", "YouTube"),
        ("please launch Spotify app", "Spotify"),
        ("यूट्यूब खोलो", "यूट्यूब"),
    ],
)
def test_opening_apps_is_recognised(text, app):
    cmd = parse_phone_command(text)
    assert cmd is not None and cmd.kind == "open_app"
    assert cmd.parameters == {"app": app}


@pytest.mark.parametrize(
    "text",
    [
        "open the door",
        "darwaza kholo",
        "bank account kholna hai",
        "open my alarms",
        "meeting link open karo",
        "YouTube kal kholna",
    ],
)
def test_not_an_app_to_open(text):
    cmd = parse_phone_command(text)
    assert cmd is None or cmd.kind != "open_app"


def test_the_reply_says_the_phone_is_doing_it_never_that_it_is_done():
    call = call_command("Adarsh", None, False)
    ctx = call.prompt_context()
    assert "DEVICE ACTION: CALL_CONTACT" in ctx and "3-second" in ctx
    assert "never say the call connected" in ctx
    assert call.action_dict() == {
        "action_type": "call_contact",
        "parameters": {"contact": "Adarsh"},
        "description": "Adarsh",
        "status": "device_pending",
    }
    wa = call_command("Adarsh", None, True)
    assert "WhatsApp chat with Adarsh" in wa.prompt_context()
    app = open_app_command("YouTube")
    assert "open the YouTube app" in app.prompt_context()
    assert app.action_dict()["parameters"] == {"app": "YouTube"}


def test_the_form_maps_calls_and_apps_to_phone_actions():
    req = from_understanding(UnderstoodRequest(action="call_contact", contact="Mummy"), [])
    assert req.kind == "device" and req.payload.parameters == {"contact": "Mummy"}
    num = from_understanding(
        UnderstoodRequest(action="call_contact", phone_number="98765 43210"), []
    )
    assert num.payload.parameters == {"number": "9876543210"}
    wa = from_understanding(
        UnderstoodRequest(action="call_contact", contact="Adarsh", via_whatsapp=True), []
    )
    assert wa.payload.parameters == {"contact": "Adarsh", "via": "whatsapp"}
    nobody = from_understanding(UnderstoodRequest(action="call_contact"), [])
    assert nobody.payload.kind == "needs_detail"
    app = from_understanding(UnderstoodRequest(action="open_app", app_name="YouTube"), [])
    assert app.payload.parameters == {"app": "YouTube"}
    none = from_understanding(UnderstoodRequest(action="open_app"), [])
    assert none.payload.kind == "needs_detail"


async def test_without_gemini_a_call_reaches_the_phone(test_session, user, monkeypatch):
    monkeypatch.setattr(understanding, "understand_request", AsyncMock(return_value=None))
    uid = str(user.id)
    turn = await understand_turn("Adarsh ko call krna", uid, test_session, "UTC")
    assert turn.kind == "device"
    out = await carry_out(turn, "Adarsh ko call krna", uid, test_session, "UTC")
    assert out.action["action_type"] == "call_contact"
    assert out.action["parameters"] == {"contact": "Adarsh"}


async def test_without_gemini_whatsapp_kholo_opens_the_app_not_a_chat(
    test_session, user, monkeypatch
):
    monkeypatch.setattr(understanding, "understand_request", AsyncMock(return_value=None))
    uid = str(user.id)
    turn = await understand_turn("whatsapp kholo", uid, test_session, "UTC")
    assert turn.kind == "device" and turn.payload.kind == "open_app"


async def test_without_gemini_a_call_later_is_still_a_task(test_session, user, monkeypatch):
    monkeypatch.setattr(understanding, "understand_request", AsyncMock(return_value=None))
    turn = await understand_turn(
        "kal Adarsh ko call karna yaad dilana", str(user.id), test_session, "UTC"
    )
    assert turn.kind != "device"
