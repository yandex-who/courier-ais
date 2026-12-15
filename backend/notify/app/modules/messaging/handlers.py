from __future__ import annotations

import logging

from common.events import (
    ORDER_ASSIGNED,
    ORDER_CREATED,
    ORDER_ETA_CHANGED,
    ORDER_RELEASED,
    ORDER_STATUS_CHANGED,
)

from .planner import plan_notifications

log = logging.getLogger(__name__)

HANDLED = (
    ORDER_CREATED,
    ORDER_ASSIGNED,
    ORDER_RELEASED,
    ORDER_STATUS_CHANGED,
    ORDER_ETA_CHANGED,
)


def register(consumer, repository):
    for event_type in HANDLED:
        _register_one(consumer, repository, event_type)


def _register_one(consumer, repository, event_type):
    @consumer.on(event_type)
    async def handler(envelope, session):
        event = envelope.parse()
        planned = plan_notifications(
            envelope.event_type, event.model_dump(mode="json")
        )
        added = await repository.add_for_event(session, envelope.event_id, planned)
        log.info(
            "notifications event=%s recipients=%d rows_added=%d",
            envelope.event_type,
            len(planned),
            added,
        )
