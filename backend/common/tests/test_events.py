from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from common.enums import Initiator, OrderStatus
from common.event_models import Address, EventEnvelope, OrderAssigned, OrderCreated, OrderSnapshot


def snapshot(**kw) -> OrderSnapshot:
    base = dict(
        order_id=1, status=OrderStatus.CREATED, source="client", client_id=7,
        pickup=Address(text="Невский пр., 1", lat=59.93, lon=30.33),
        dropoff=Address(text="Лиговский пр., 10", lat=59.92, lon=30.35),
        recipient_phone="+79990001122", created_at=datetime.now(timezone.utc),
    )
    base.update(kw)
    return OrderSnapshot(**base)


def test_envelope_roundtrip():
    env = EventEnvelope.wrap(OrderCreated(order=snapshot()), producer="core")
    restored = EventEnvelope.model_validate_json(env.model_dump_json())
    parsed = restored.parse()
    assert isinstance(parsed, OrderCreated) and parsed.order.order_id == 1
    assert restored.event_type == "order.created"


def test_assigned_event_type():
    env = EventEnvelope.wrap(OrderAssigned(order=snapshot(), courier_id=5, initiator=Initiator.SYSTEM), "core")
    assert env.event_type == "order.assigned"


def test_courier_user_id_is_part_of_snapshot_contract():
    env = EventEnvelope.wrap(
        OrderAssigned(
            order=snapshot(courier_id=5, courier_user_id=42),
            courier_id=5,
            initiator=Initiator.SYSTEM,
        ),
        "core",
    )
    parsed = EventEnvelope.model_validate_json(env.model_dump_json()).parse()
    assert parsed.order.courier_id == 5
    assert parsed.order.courier_user_id == 42


def test_unknown_event_type_fails():
    env = EventEnvelope(event_type="nope", producer="x", payload={})
    with pytest.raises(ValueError):
        env.parse()


def test_bad_coordinates_rejected():
    with pytest.raises(ValidationError):
        Address(text="x", lat=123, lon=0)
