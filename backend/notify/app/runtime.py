from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

from common import config
from common.messaging import BaseConsumer, connect

from app.models import ProcessedEvent
from app.modules.messaging import handlers as notification_handlers
from app.modules.messaging.contacts import CoreContactsClient
from app.modules.messaging.providers import SmtpEmailSender, make_push_provider
from app.modules.messaging.repository import NotificationRepository
from app.modules.messaging.sender import NotificationSender

log = logging.getLogger(__name__)


@dataclass
class Runtime:
    connection: object
    http: httpx.AsyncClient
    notification_sender: NotificationSender

    async def stop(self) -> None:
        await self.notification_sender.stop()
        await self.connection.close()
        await self.http.aclose()


async def start_runtime(session_factory) -> Runtime:
    http = httpx.AsyncClient(timeout=httpx.Timeout(3.0))
    contacts = CoreContactsClient(http)
    notification_repo = NotificationRepository()

    notification_sender = NotificationSender(
        session_factory,
        notification_repo,
        contacts,
        make_push_provider(),
        SmtpEmailSender.from_env(),
        lease_seconds=config.NOTIFY_SENDER_LEASE_SECONDS,
        retention_days=config.NOTIFY_RETENTION_DAYS,
        processed_retention_days=config.NOTIFY_PROCESSED_RETENTION_DAYS,
    )

    connection = await connect(config.RABBITMQ_URL)
    push_email = BaseConsumer(
        connection, "notify.push_email", session_factory, ProcessedEvent
    )
    notification_handlers.register(push_email, notification_repo)
    await push_email.start()
    if config.NOTIFY_SENDER_ENABLED:
        notification_sender.start()
    else:
        log.info("notification sender disabled by NOTIFY_SENDER_ENABLED")

    log.info("notify runtime started")
    return Runtime(connection=connection, http=http, notification_sender=notification_sender)
