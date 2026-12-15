from __future__ import annotations

from datetime import datetime, timezone

import pytest

from common.enums import Initiator, OrderStatus
from common.event_models import (
    Address,
    EventEnvelope,
    OrderAssigned,
    OrderCreated,
    OrderEtaChanged,
    OrderReleased,
    OrderSnapshot,
    OrderStatusChanged,
)
from common.events import (
    ORDER_ASSIGNED,
    ORDER_CREATED,
    ORDER_ETA_CHANGED,
    ORDER_RELEASED,
    ORDER_STATUS_CHANGED,
)
from app.modules.messaging.planner import plan_notifications

NOW = datetime(2026, 1, 10, 10, 0, tzinfo=timezone.utc)


def snapshot(**overrides) -> OrderSnapshot:
    data = dict(
        order_id=1050,
        status=OrderStatus.CREATED,
        source="client",
        client_id=1,
        pickup=Address(text="Лиговский пр., д. 50", lat=59.92, lon=30.36),
        dropoff=Address(text="Невский пр., д. 28", lat=59.9355, lon=30.3257),
        recipient_phone="+79111234567",
        created_at=NOW,
    )
    data.update(overrides)
    return OrderSnapshot(**data)


def payload(model) -> dict:
    return model.model_dump(mode="json")


def test_created_maps_to_client_notification():
    event = OrderCreated(order=snapshot())
    planned = plan_notifications(ORDER_CREATED, payload(event))
    assert len(planned) == 1
    item = planned[0]
    assert item.user_id == 1
    assert item.order_id == 1050
    assert item.type == "order_created"
    assert "1050" in item.text


def test_assigned_notifies_client_and_courier_by_user_id():
    order = snapshot(
        status=OrderStatus.ASSIGNED, courier_id=777, courier_user_id=501
    )
    event = OrderAssigned(order=order, courier_id=777, initiator=Initiator.SYSTEM)
    planned = plan_notifications(ORDER_ASSIGNED, payload(event))
    assert [(p.user_id, p.type) for p in planned] == [
        (1, "courier_assigned"),
        (501, "courier_assigned"),
    ]
    assert "Новый заказ" in planned[1].text
    assert "777" not in [p.user_id for p in planned]


def test_assigned_without_courier_user_id_still_notifies_client():
    order = snapshot(status=OrderStatus.ASSIGNED, courier_id=777)
    event = OrderAssigned(order=order, courier_id=777, initiator=Initiator.SYSTEM)
    planned = plan_notifications(ORDER_ASSIGNED, payload(event))
    assert [p.user_id for p in planned] == [1]


def test_released_by_courier_notifies_client_only():
    order = snapshot(status=OrderStatus.CREATED, courier_id=None)
    event = OrderReleased(
        order=order,
        previous_courier_id=777,
        previous_courier_user_id=501,
        initiator=Initiator.COURIER,
        reason="сломалось",
    )
    planned = plan_notifications(ORDER_RELEASED, payload(event))
    assert [(p.user_id, p.type) for p in planned] == [(1, "order_removed")]


def test_released_by_admin_notifies_client_and_previous_courier():
    order = snapshot(status=OrderStatus.CREATED, courier_id=None)
    event = OrderReleased(
        order=order,
        previous_courier_id=777,
        previous_courier_user_id=501,
        initiator=Initiator.ADMIN,
        reason="переназначение",
    )
    planned = plan_notifications(ORDER_RELEASED, payload(event))
    assert [(p.user_id, p.type) for p in planned] == [
        (1, "order_removed"),
        (501, "order_removed"),
    ]
    assert "снят с вас" in planned[1].text


@pytest.mark.parametrize(
    ("new_status", "expected_type"),
    [
        (OrderStatus.PICKED_UP, "courier_on_the_way"),
        (OrderStatus.IN_TRANSIT, "courier_on_the_way"),
        (OrderStatus.DELIVERED, "delivered"),
        (OrderStatus.CANCELLED, "cancelled"),
    ],
)
def test_status_changed_maps_to_client_notification(new_status, expected_type):
    order = snapshot(status=new_status, courier_id=777, courier_user_id=501)
    event = OrderStatusChanged(
        order=order,
        old_status=OrderStatus.ASSIGNED,
        new_status=new_status,
        initiator=Initiator.COURIER,
    )
    planned = plan_notifications(ORDER_STATUS_CHANGED, payload(event))
    assert planned[0].user_id == 1
    assert planned[0].type == expected_type
    courier_planned = [p for p in planned if p.user_id == 501]
    if new_status is OrderStatus.CANCELLED:
        assert [(p.user_id, p.type) for p in courier_planned] == [(501, "cancelled")]
    else:
        assert courier_planned == []


@pytest.mark.parametrize("new_status", [OrderStatus.ASSIGNED, OrderStatus.CREATED])
def test_non_notifying_statuses_are_skipped(new_status):
    order = snapshot(status=new_status, courier_id=None, courier_user_id=None)
    event = OrderStatusChanged(
        order=order,
        old_status=OrderStatus.ASSIGNED,
        new_status=new_status,
        initiator=Initiator.SYSTEM,
    )
    assert plan_notifications(ORDER_STATUS_CHANGED, payload(event)) == []


def test_test_order_is_skipped():
    event = OrderCreated(order=snapshot(is_test=True))
    assert plan_notifications(ORDER_CREATED, payload(event)) == []


def test_partner_order_has_no_client_recipient():
    order = snapshot(source="partner", client_id=None, partner_id=5)
    event = OrderCreated(order=order)
    assert plan_notifications(ORDER_CREATED, payload(event)) == []


def test_eta_changed_with_client_uses_local_time():
    event = OrderEtaChanged(order_id=1050, client_id=1, new_eta=NOW)
    planned = plan_notifications(ORDER_ETA_CHANGED, payload(event))
    assert len(planned) == 1
    assert planned[0].user_id == 1
    assert planned[0].order_id == 1050
    assert planned[0].type == "eta_changed"
    assert "13:00" in planned[0].text


def test_eta_changed_without_client_is_skipped():
    event = OrderEtaChanged(order_id=1050, client_id=None, new_eta=NOW)
    assert plan_notifications(ORDER_ETA_CHANGED, payload(event)) == []
