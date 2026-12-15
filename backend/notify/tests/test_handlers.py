from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from common.enums import Initiator, OrderStatus
from common.event_models import (
    Address,
    EventEnvelope,
    OrderAssigned,
    OrderStatusChanged,
    OrderSnapshot,
)
from common.events import ORDER_ASSIGNED, ORDER_CREATED
from app.modules.messaging import handlers

NOW = datetime(2026, 1, 10, 10, 0, tzinfo=timezone.utc)


class FakeConsumer:
    def __init__(self) -> None:
        self.handlers = {}

    def on(self, event_type):
        def decorator(fn):
            self.handlers[event_type] = fn
            return fn

        return decorator


class FakeRepository:
    def __init__(self) -> None:
        self.calls = []

    async def add_for_event(self, session, event_id, planned):
        self.calls.append((event_id, list(planned)))
        return len(planned) * 2


def snapshot(**overrides) -> OrderSnapshot:
    data = dict(
        order_id=1050,
        status=OrderStatus.ASSIGNED,
        source="client",
        client_id=1,
        courier_id=777,
        courier_user_id=501,
        pickup=Address(text="Лиговский пр., д. 50", lat=59.92, lon=30.36),
        dropoff=Address(text="Невский пр., д. 28", lat=59.9355, lon=30.3257),
        recipient_phone="+79111234567",
        created_at=NOW,
    )
    data.update(overrides)
    return OrderSnapshot(**data)


def test_register_attaches_handlers_and_parses_event():
    consumer, repo = FakeConsumer(), FakeRepository()
    handlers.register(consumer, repo)
    assert set(consumer.handlers) == {
        ORDER_CREATED,
        ORDER_ASSIGNED,
        "order.released",
        "order.status_changed",
        "order.eta_changed",
    }

    envelope = EventEnvelope.wrap(
        OrderAssigned(order=snapshot(), courier_id=777, initiator=Initiator.SYSTEM),
        "core",
    )
    asyncio.run(consumer.handlers[ORDER_ASSIGNED](envelope, session=object()))

    assert len(repo.calls) == 1
    event_id, planned = repo.calls[0]
    assert event_id == envelope.event_id
    assert [p.user_id for p in planned] == [1, 501]
    assert [p.type for p in planned] == ["courier_assigned", "courier_assigned"]


def test_handler_skips_events_without_recipient():
    consumer, repo = FakeConsumer(), FakeRepository()
    handlers.register(consumer, repo)
    order = snapshot(
        status=OrderStatus.ASSIGNED,
        client_id=None,
        partner_id=5,
        source="partner",
        courier_id=None,
        courier_user_id=None,
    )
    envelope = EventEnvelope.wrap(
        OrderStatusChanged(
            order=order,
            old_status=OrderStatus.ASSIGNED,
            new_status=OrderStatus.CANCELLED,
            initiator=Initiator.SYSTEM,
        ),
        "core",
    )
    asyncio.run(consumer.handlers["order.status_changed"](envelope, session=object()))
    assert repo.calls[0][1] == []
