from __future__ import annotations

import asyncio
import logging
import os
import smtplib
from email.message import EmailMessage
from typing import Protocol

log = logging.getLogger(__name__)


class PushProvider(Protocol):
    """Контракт push-провайдера.

    Сейчас реализован только мок. Настоящий провайдер (Expo Push Service / FCM)
    достаточно добавить рядом и вернуть из make_push_provider — sender и
    остальной сервис при этом не меняются. Устройство передаётся токеном,
    данные для перехода в приложение — в data.
    """

    async def send(
        self,
        device_token: str,
        title: str,
        body: str,
        data: dict | None = None,
    ) -> None: ...


class LogPushProvider:
    # sender не должен помечать уведомление sent, если провайдер — мок.
    is_mock = True

    async def send(
        self,
        device_token: str,
        title: str,
        body: str,
        data: dict | None = None,
    ) -> None:
        log.info("PUSH [mock] %s: %s data=%s", title, body, data)


def make_push_provider(provider: str | None = None) -> PushProvider:
    name = (provider or os.environ.get("PUSH_PROVIDER", "mock")).lower()
    if name == "mock":
        return LogPushProvider()
    raise RuntimeError(
        f"Неизвестный PUSH_PROVIDER: {name!r}. Реализован только mock; "
        "для реальных пушей добавьте провайдер (Expo Push Service) и ветку здесь."
    )


class SmtpEmailSender:
    FOOTER = "\n\nЭто автоматическое сообщение курьерской службы, отвечать на него не нужно."

    def __init__(
        self,
        host: str,
        port: int,
        sender: str,
        user: str | None = None,
        password: str | None = None,
        starttls: bool = False,
        use_ssl: bool = False,
        smtp_factory=None,
    ) -> None:
        self.host, self.port, self.sender = host, port, sender
        self.user, self.password, self.starttls = user, password, starttls
        self.use_ssl = use_ssl
        # None — выбрать SMTP/SMTP_SSL в момент отправки; тесты передают fake.
        self._factory = smtp_factory

    @classmethod
    def from_env(cls) -> "SmtpEmailSender":
        return cls(
            host=os.environ.get("SMTP_HOST", "mailhog"),
            port=int(os.environ.get("SMTP_PORT", "1025")),
            sender=os.environ.get("SMTP_FROM", "noreply@courier.local"),
            user=os.environ.get("SMTP_USER") or None,
            password=os.environ.get("SMTP_PASSWORD") or None,
            starttls=os.environ.get("SMTP_STARTTLS", "false").lower() == "true",
            use_ssl=os.environ.get("SMTP_SSL", "false").lower() == "true",
        )

    def _send_sync(
        self,
        to: str,
        subject: str,
        body: str,
        message_id: str | None = None,
    ) -> None:
        if not self.host:
            raise RuntimeError("SMTP_HOST не задан: e-mail отправить некуда")
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = self.sender, to, subject
        if message_id:
            # Стабильный Message-ID помогает почтовым серверам распознавать
            # повторную отправку одной и той же строки после сбоя.
            message["Message-ID"] = message_id
        message.set_content(body + self.FOOTER)

        factory = self._factory or (smtplib.SMTP_SSL if self.use_ssl else smtplib.SMTP)
        with factory(self.host, self.port, timeout=10) as smtp:
            if self.starttls and not self.use_ssl:
                smtp.starttls()
            if self.user:
                smtp.login(self.user, self.password or "")
            smtp.send_message(message)

    async def send(
        self,
        to: str,
        subject: str,
        body: str,
        message_id: str | None = None,
    ) -> None:
        await asyncio.to_thread(
            self._send_sync, to, subject, body, message_id
        )  # smtplib блокирующий
