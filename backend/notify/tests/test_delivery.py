from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.modules.messaging.contacts import Contacts, ContactsUnavailable
from app.modules.messaging.providers import (
    LogPushProvider,
    SmtpEmailSender,
    make_push_provider,
)
from app.modules.messaging.sender import deliver_one

NOW = datetime(2026, 1, 10, 10, 0, tzinfo=timezone.utc)


class RecordingContacts:
    def __init__(self, value: Contacts | None = None, fail: Exception | None = None) -> None:
        self.value, self.fail = value, fail
        self.calls: list[int] = []

    async def get(self, user_id: int) -> Contacts | None:
        self.calls.append(user_id)
        if self.fail is not None:
            raise self.fail
        return self.value


class RecordingPush:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def send(self, device_token, title, body, data=None) -> None:
        self.calls.append(
            {"device_token": device_token, "title": title, "body": body, "data": data}
        )


class RecordingEmail:
    def __init__(self, fail: Exception | None = None) -> None:
        self.calls: list[tuple[str, str, str, str | None]] = []
        self.fail = fail

    async def send(self, to, subject, body, message_id=None) -> None:
        if self.fail is not None:
            raise self.fail
        self.calls.append((to, subject, body, message_id))


def make_row(**overrides) -> SimpleNamespace:
    data = dict(
        id=10,
        user_id=1,
        order_id=1050,
        type="delivered",
        channel="push",
        text="Заказ №1050 доставлен.",
        status="pending",
        attempts=0,
        next_attempt_at=None,
        last_error=None,
        sent_at=None,
    )
    data.update(overrides)
    return SimpleNamespace(**data)


def run(
    row,
    *,
    contacts=None,
    push=None,
    email=None,
    now=NOW,
    max_attempts=3,
    transient_max_attempts=10,
    contacts_cache=None,
):
    return asyncio.run(
        deliver_one(
            row,
            contacts=contacts or RecordingContacts(Contacts("client@example.com", "token-1")),
            push=push or RecordingPush(),
            email=email or RecordingEmail(),
            now=now,
            max_attempts=max_attempts,
            transient_max_attempts=transient_max_attempts,
            contacts_cache=contacts_cache,
        )
    )


def test_push_channel_is_sent_with_data():
    push = RecordingPush()
    row = make_row()
    assert run(row, push=push) == "sent"
    assert row.status == "sent"
    assert row.attempts == 1
    assert row.sent_at == NOW
    assert push.calls[0]["device_token"] == "token-1"
    assert push.calls[0]["data"] == {
        "order_id": 1050,
        "type": "delivered",
        "notification_id": 10,
    }


def test_email_channel_is_sent_to_core_email():
    email = RecordingEmail()
    row = make_row(channel="email")
    assert run(row, email=email) == "sent"
    assert email.calls[0][0] == "client@example.com"
    assert "Заказ доставлен" in email.calls[0][1]
    assert email.calls[0][3] == "<notification-10@courier-ais.local>"


def test_mock_push_provider_is_skipped_not_sent():
    row = make_row()
    status = run(row, push=LogPushProvider())
    assert status == "skipped"
    assert row.status == "skipped"
    assert row.last_error == "mock push provider"


def test_contacts_are_cached_per_batch():
    contacts = RecordingContacts(Contacts("client@example.com", "token-1"))
    cache: dict = {}
    assert run(make_row(id=1, channel="push"), contacts=contacts, contacts_cache=cache) == "sent"
    assert run(make_row(id=2, channel="email"), contacts=contacts, contacts_cache=cache) == "sent"
    assert contacts.calls == [1]


def test_email_falls_back_to_dev_address_when_contacts_404():
    email = RecordingEmail()
    row = make_row(channel="email")
    status = run(row, contacts=RecordingContacts(None), email=email)
    assert status == "sent"
    assert email.calls[0][0] == "user-1@courier-ais.local"


def test_push_without_device_token_is_skipped_not_failed():
    push = RecordingPush()
    row = make_row()
    status = run(row, contacts=RecordingContacts(Contacts("client@example.com", None)), push=push)
    assert status == "skipped"
    assert row.last_error == "no device token"
    assert push.calls == []


def test_email_without_email_is_skipped():
    row = make_row(channel="email")
    status = run(row, contacts=RecordingContacts(Contacts(None, "token-1")))
    assert status == "skipped"
    assert row.last_error == "no email"


def test_failed_attempt_retries_with_backoff_then_fails():
    email = RecordingEmail(fail=ConnectionRefusedError("smtp down"))
    row = make_row(channel="email")
    contacts = RecordingContacts(Contacts("client@example.com", None))

    assert run(row, contacts=contacts, email=email, now=NOW) == "pending"
    assert row.attempts == 1
    assert row.next_attempt_at == NOW + timedelta(seconds=30)
    assert "smtp down" in row.last_error

    second = NOW + timedelta(seconds=30)
    assert run(row, contacts=contacts, email=email, now=second) == "pending"
    assert row.attempts == 2
    assert row.next_attempt_at == second + timedelta(seconds=60)

    third = second + timedelta(seconds=60)
    assert run(row, contacts=contacts, email=email, now=third) == "failed"
    assert row.attempts == 3
    assert row.next_attempt_at is None


def test_contacts_unavailable_is_retried_not_failed_immediately():
    row = make_row(channel="email")
    status = run(
        row,
        contacts=RecordingContacts(fail=ContactsUnavailable("core is down")),
        email=RecordingEmail(),
    )
    assert status == "pending"
    assert row.attempts == 1
    assert "contacts" in row.last_error


def test_contacts_unavailable_uses_transient_budget_not_send_budget():
    row = make_row(channel="email")
    contacts = RecordingContacts(fail=ContactsUnavailable("core is down"))
    # Три падения подряд — это ещё pending, а не failed, как было бы с max_attempts=3.
    for _ in range(3):
        status = run(row, contacts=contacts, email=RecordingEmail(), transient_max_attempts=5)
        assert status == "pending"
    assert row.attempts == 3
    # На пятой попытке — failed.
    for _ in range(2):
        status = run(row, contacts=contacts, email=RecordingEmail(), transient_max_attempts=5)
    assert status == "failed"


def test_unknown_channel_is_skipped():
    row = make_row(channel="sms")
    assert run(row) == "skipped"
    assert "unknown channel" in row.last_error


def test_make_push_provider_mock_and_unknown():
    provider = make_push_provider("mock")
    assert isinstance(provider, LogPushProvider)
    assert provider.is_mock is True
    with pytest.raises(RuntimeError):
        make_push_provider("expo")


def test_log_push_provider_does_not_log_device_token(caplog):
    with caplog.at_level(logging.INFO):
        asyncio.run(
            LogPushProvider().send(
                "secret-device-token",
                "Заказ доставлен",
                "Заказ №1050 доставлен.",
                data={"order_id": 1050},
            )
        )
    assert "PUSH [mock]" in caplog.text
    assert "1050" in caplog.text
    assert "secret-device-token" not in caplog.text


def test_smtp_sender_sends_message():
    sent: list = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            self.host, self.port = host, port

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def send_message(self, message):
            sent.append(message)

    sender = SmtpEmailSender(
        host="mailhog", port=1025, sender="no-reply@test", smtp_factory=FakeSMTP
    )
    asyncio.run(
        sender.send(
            "user-1@courier-ais.local",
            "Тема",
            "Текст",
            message_id="<notification-10@courier-ais.local>",
        )
    )

    assert len(sent) == 1
    message = sent[0]
    assert message["To"] == "user-1@courier-ais.local"
    assert message["From"] == "no-reply@test"
    assert message["Subject"] == "Тема"
    assert message["Message-ID"] == "<notification-10@courier-ais.local>"
    assert "Текст" in message.get_content()


def test_smtp_sender_without_host_fails():
    sender = SmtpEmailSender(host="", port=1025, sender="no-reply@test")
    with pytest.raises(RuntimeError):
        asyncio.run(sender.send("user-1@courier-ais.local", "Тема", "Текст"))
