"""Отмена заказа (M3, задача 6): обязательная причина, права по ролям,
история + событие order.status_changed в одной транзакции.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from common.enums import Initiator, OrderStatus
from common.event_models import EventEnvelope, OrderStatusChanged

from tests.orders.conftest import bearer, db_snapshot, register, seed_order, user_id_of


@pytest.fixture()
def seeded(client: TestClient):
    maria = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    courier = register(client, "Иван", "ivan@example.com", "+79111234567", "courier")
    admin = register(client, "Админ", "admin@example.com", "+79117770002", "admin")
    maria_uid = user_id_of(maria["access_token"])
    return {
        "maria": maria, "courier": courier, "admin": admin,
        "created": seed_order(client_id=maria_uid, status="created"),
        "assigned": seed_order(client_id=maria_uid, status="assigned"),
        "picked": seed_order(client_id=maria_uid, status="picked_up"),
        "in_transit": seed_order(client_id=maria_uid, status="in_transit"),
        "delivered": seed_order(client_id=maria_uid, status="delivered"),
    }


def _cancel(client, token, order_id, reason="Передумал"):
    return client.post(f"/v1/orders/{order_id}/cancel",
                       json={"reason": reason}, headers=bearer(token))


class TestCancelOrder:
    def test_client_cancels_created(self, client, seeded):
        r = _cancel(client, seeded["maria"]["access_token"], seeded["created"])
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "cancelled"

    def test_client_cancels_assigned(self, client, seeded):
        r = _cancel(client, seeded["maria"]["access_token"], seeded["assigned"])
        assert r.status_code == 200

    def test_history_and_event_one_transaction(self, client, seeded):
        _cancel(client, seeded["maria"]["access_token"], seeded["created"], reason="Передумал")

        orders, history, outbox = db_snapshot()
        assert [o.status for o in orders if o.id == seeded["created"]] == [OrderStatus.CANCELLED]

        h = next(x for x in history if x.order_id == seeded["created"])
        assert h.from_status == OrderStatus.CREATED
        assert h.to_status == OrderStatus.CANCELLED
        assert h.initiator == Initiator.CLIENT
        assert h.reason == "Передумал"
        assert h.initiator_id is not None

        # Ровно одно событие order.status_changed с new_status=cancelled.
        cancels = [row for row in outbox if row.event_type == "order.status_changed"]
        assert len(cancels) == 1
        payload = EventEnvelope.model_validate(cancels[0].payload).parse()
        assert isinstance(payload, OrderStatusChanged)
        assert payload.old_status == OrderStatus.CREATED
        assert payload.new_status == OrderStatus.CANCELLED
        assert payload.initiator == Initiator.CLIENT
        assert payload.comment == "Передумал"
        assert payload.order.status == OrderStatus.CANCELLED

    def test_client_cancel_after_pickup_409(self, client, seeded):
        r = _cancel(client, seeded["maria"]["access_token"], seeded["picked"])
        assert r.status_code == 409
        body = r.json()
        assert body["code"] == "invalid_transition"
        assert body["current_status"] == "picked_up"

    def test_admin_cancels_in_transit(self, client, seeded):
        r = _cancel(client, seeded["admin"]["access_token"], seeded["in_transit"],
                    reason="Проблема с заказом")
        assert r.status_code == 200
        assert r.json()["status"] == "cancelled"

    def test_admin_cannot_cancel_delivered_409(self, client, seeded):
        r = _cancel(client, seeded["admin"]["access_token"], seeded["delivered"])
        assert r.status_code == 409
        assert r.json()["code"] == "invalid_transition"

    def test_courier_role_403(self, client, seeded):
        r = _cancel(client, seeded["courier"]["access_token"], seeded["created"])
        assert r.status_code == 403

    def test_foreign_order_404(self, client, seeded):
        oleg = register(client, "Олег", "oleg@example.com", "+79117770003", "client")
        r = _cancel(client, oleg["access_token"], seeded["created"])
        assert r.status_code == 404

    def test_missing_reason_422(self, client, seeded):
        r = client.post(f"/v1/orders/{seeded['created']}/cancel",
                        json={}, headers=bearer(seeded["maria"]["access_token"]))
        assert r.status_code == 422

    def test_empty_reason_422(self, client, seeded):
        r = _cancel(client, seeded["maria"]["access_token"], seeded["created"], reason="")
        assert r.status_code == 422

    def test_double_cancel_409(self, client, seeded):
        _cancel(client, seeded["maria"]["access_token"], seeded["created"])
        r = _cancel(client, seeded["maria"]["access_token"], seeded["created"])
        assert r.status_code == 409  # из конечного статуса выйти нельзя

    def test_no_token_401(self, client, seeded):
        r = client.post(f"/v1/orders/{seeded['created']}/cancel", json={"reason": "x"})
        assert r.status_code == 401
