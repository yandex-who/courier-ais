from __future__ import annotations

import logging

from common.events import (
    ORDER_ASSIGNED,
    ORDER_CREATED,
    ORDER_RELEASED,
    ORDER_STATUS_CHANGED,
)

from .planner import plan_webhook
from .url_policy import is_allowed

log = logging.getLogger(__name__)

HANDLED = (ORDER_CREATED, ORDER_ASSIGNED, ORDER_RELEASED, ORDER_STATUS_CHANGED)


def register(consumer, repository, partners, allow_private: bool) -> None:
    for event_type in HANDLED:
        _register_one(consumer, repository, partners, allow_private, event_type)


def _register_one(consumer, repository, partners, allow_private: bool, event_type: str) -> None:
    @consumer.on(event_type)
    async def handler(envelope, session) -> None:
        planned = plan_webhook(envelope.event_type, envelope.payload, envelope.occurred_at.isoformat()
                               if hasattr(envelope.occurred_at, "isoformat") else str(envelope.occurred_at))
        if planned is None:
            return
        partner_id, body = planned

        config = await partners.get(partner_id)       # PartnerConfigUnavailable уходит наверх: ретраи и DLQ
        if config is None or not config.url:
            log.info("webhook skipped: partner=%s has no webhook url", partner_id)
            return
        if not is_allowed(config.url, allow_private):
            log.warning("webhook skipped: partner=%s url is not allowed", partner_id)
            return
        await repository.enqueue(session, event_id=envelope.event_id, partner_id=partner_id,
                                 order_id=body["order_id"], url=config.url, payload=body)
