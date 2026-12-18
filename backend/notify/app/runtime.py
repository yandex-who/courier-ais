from __future__ import annotations

import logging
import os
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
from app.modules.webhooks import handlers as webhook_handlers
from app.modules.webhooks.partner_client import CorePartnerClient
from app.modules.webhooks.repository import WebhookRepository
from app.modules.webhooks.sender import WebhookSender

log = logging.getLogger(__name__)


@dataclass
class Runtime:
    connection: object
    http: httpx.AsyncClient
    webhook_http: httpx.AsyncClient
    notification_sender: NotificationSender
    webhook_sender: WebhookSender

    async def stop(self) -> None:
        await self.notification_sender.stop()
        await self.webhook_sender.stop()
        await self.connection.close()
        await self.http.aclose()
        await self.webhook_http.aclose()


async def start_runtime(session_factory) -> Runtime:
    http = httpx.AsyncClient(timeout=httpx.Timeout(3.0))
    webhook_http = httpx.AsyncClient(
        timeout=httpx.Timeout(float(os.environ.get("WEBHOOK_TIMEOUT_SECONDS", "5"))), follow_redirects=False
    )
    contacts = CoreContactsClient(http)
    partners = CorePartnerClient(http)

    notification_repo = NotificationRepository()
    webhook_repo = WebhookRepository()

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
    webhook_sender = WebhookSender(session_factory, webhook_repo, partners, webhook_http)

    connection = await connect(config.RABBITMQ_URL)
    push_email = BaseConsumer(
        connection, "notify.push_email", session_factory, ProcessedEvent
    )
    notification_handlers.register(push_email, notification_repo)
    await push_email.start()
    if config.NOTIFY_SENDER_ENABLED:
        notification_sender.start()
        webhook_sender.start()
    else:
        log.info("notification sender disabled by NOTIFY_SENDER_ENABLED")

    hooks = BaseConsumer(connection, "notify.webhooks", session_factory, ProcessedEvent)
    webhook_handlers.register(hooks, webhook_repo, partners, webhook_sender.allow_private)
    await hooks.start()

    log.info("notify runtime started")
    return Runtime(
        connection=connection,
        http=http,
        webhook_http=webhook_http,
        notification_sender=notification_sender,
        webhook_sender=webhook_sender
    )
