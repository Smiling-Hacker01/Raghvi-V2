"""Tests for push delivery: PushService, device registration, briefing push."""

from datetime import UTC, datetime

import pytest

from app.models.device_token import DeviceToken
from app.models.reminder import Reminder
from app.models.task import Task
from app.services.device_service import DeviceService
from app.services.notification_service import NotificationService
from app.services.push import FakePushProvider, PushMessage, PushService
from app.services.scheduler import run_daily_briefings


@pytest.fixture
def fake_push():
    provider = FakePushProvider()
    PushService.set_provider(provider)
    yield provider
    PushService.set_provider(None)


def _naive_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


async def test_send_to_user_delivers_to_all_devices(test_session, user, fake_push):
    test_session.add_all(
        [
            DeviceToken(user_id=str(user.id), token="tok-a"),
            DeviceToken(user_id=str(user.id), token="tok-b"),
        ]
    )
    await test_session.commit()

    delivered = await PushService.send_to_user(
        str(user.id), PushMessage(title="Hi", body="there"), test_session
    )

    assert delivered == 2
    assert len(fake_push.sent) == 2


async def test_send_to_user_without_devices_returns_zero(test_session, user, fake_push):
    delivered = await PushService.send_to_user(
        str(user.id), PushMessage(title="Hi", body="there"), test_session
    )
    assert delivered == 0
    assert fake_push.sent == []


async def test_deliver_reminder_pushes_to_device(test_session, user, fake_push):
    test_session.add(DeviceToken(user_id=str(user.id), token="tok"))
    task = Task(user_id=str(user.id), title="Pay bill")
    test_session.add(task)
    await test_session.flush()
    reminder = Reminder(task_id=task.id, user_id=str(user.id), reminder_time=_naive_now())
    test_session.add(reminder)
    await test_session.commit()

    accepted = await NotificationService.deliver_reminder(reminder, test_session)

    assert accepted is True
    assert len(fake_push.sent) == 1
    assert fake_push.sent[0][1].data["type"] == "reminder"


async def test_device_register_is_idempotent_and_unregister(test_session, user):
    first = await DeviceService.register(str(user.id), "tok-1", "android", test_session)
    again = await DeviceService.register(str(user.id), "tok-1", "android", test_session)
    assert again.id == first.id  # same row, not a duplicate

    assert await DeviceService.unregister(str(user.id), "tok-1", test_session) is True
    assert await DeviceService.unregister(str(user.id), "tok-1", test_session) is False


async def test_register_empty_token_rejected(test_session, user):
    with pytest.raises(ValueError):
        await DeviceService.register(str(user.id), "   ", "android", test_session)


# 08:30 in India (the default timezone): just after the default 8:00 morning time.
MORNING = datetime(2026, 12, 22, 3, 0, tzinfo=UTC)


async def test_daily_briefings_pushes_to_opted_in_user(test_session, user, fake_push):
    user.preferences = {"briefing_opt_in": True, "quiet_hours_start": 0, "quiet_hours_end": 0}
    test_session.add(user)
    test_session.add(DeviceToken(user_id=str(user.id), token="tok"))
    await test_session.commit()

    sent = await run_daily_briefings(test_session, MORNING)

    assert sent == 1
    assert len(fake_push.sent) == 1
    assert fake_push.sent[0][1].data["type"] == "briefing"


async def test_daily_briefings_skips_opted_out_user(test_session, user, fake_push):
    user.preferences = {"briefing_opt_in": False}
    test_session.add(user)
    test_session.add(DeviceToken(user_id=str(user.id), token="tok"))
    await test_session.commit()

    assert await run_daily_briefings(test_session, MORNING) == 0
    assert fake_push.sent == []


async def test_register_device_endpoint_end_to_end(client, auth_headers):
    resp = await client.post(
        "/devices/register",
        json={"token": "abc123", "platform": "android"},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    assert resp.json()["platform"] == "android"

    assert (await client.delete("/devices/abc123", headers=auth_headers)).status_code == 204
    assert (await client.delete("/devices/abc123", headers=auth_headers)).status_code == 404
