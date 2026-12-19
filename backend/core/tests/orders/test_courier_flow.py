"""Полный цикл заказа руками курьера (задачи 9 и 11 плана, блок 3):
смена статусов «Забран»/«В пути»/«Доставлен» с историей и событием,
отказ от заказа → order.released, заказ возвращается в «Создан».

Мутации выполняет модуль orders; роуты /v1/couriers/* только идентифицируют
профиль курьера и делегируют. Здесь проверяем проводку целиком.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from common.enums import Initiator, OrderStatus
from common.event_models import EventEnvelope, OrderReleased, OrderStatusChanged

from tests.orders.conftest import bearer, db_snapshot, register, seed_courier_profile, seed_order, user_id_of


@pytest.fixture()
def seeded(client: TestClient):
    maria = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    ivan = register(client, "Иван", "ivan@example.com", "+79111234567", "courier")
    petr = register(client, "Пётр", "petr@example.com", "+79119876543", "courier")

    maria_uid = user_id_of(maria["access_token"])
    ivan_uid = user_id_of(ivan["access_token"])
    ivan_profile = seed_courier_profile(ivan_uid)
    # Пётр логинится уже с профилем — его токен несёт courier_id claim.
    petr_profile = seed_courier_profile(user_id_of(petr["access_token"]))
    petr2 = client.post("/v1/auth/login", json={
        "email": "petr@example.com", "password": "SuperPassword123"}).json()

    return {
        "maria": maria, "ivan": ivan, "petr": petr2,
        "maria_uid": maria_uid, "ivan_uid": ivan_uid,
        "ivan_profile": ivan_profile, "petr_profile": petr_profile,
    }


def _status(client, token, order_id, target):
    return client.post(f"/v1/couriers/orders/{order_id}/status",
                       json={"target_status": target}, headers=bearer(token))


def _refuse(client, token, order_id, reason="Сломалась машина"):
    return client.post(f"/v1/couriers/orders/{order_id}/refuse",
                       json={"reason": reason}, headers=bearer(token))


class TestCourierStatusFlow:
    def test_full_cycle_to_delivered(self, client, seeded):
        """Назначен → Забран → В пути → Доставлен: полный цикл API-ом."""
        oid = seed_order(client_id=seeded["maria_uid"],
                         courier_id=seeded["ivan_profile"], status="assigned")
        tok = seeded["ivan"]["access_token"]

        for target in ("picked_up", "in_transit", "delivered"):
            r = _status(client, tok, oid, target)
            assert r.status_code == 200, (target, r.text)
            assert r.json()["status"] == target

        _, history, outbox = db_snapshot()
        rows = [h for h in history if h.order_id == oid]
        assert [(h.from_status.value, h.to_status.value, h.initiator.value) for h in rows] == [
            ("assigned", "picked_up", "courier"),
            ("picked_up", "in_transit", "courier"),
            ("in_transit", "delivered", "courier"),
        ]
        assert all(h.initiator_id == seeded["ivan_uid"] for h in rows)

        events = [row for row in outbox if row.event_type == "order.status_changed"]
        assert len(events) == 3
        last = EventEnvelope.model_validate(events[-1].payload).parse()
        assert isinstance(last, OrderStatusChanged)
        assert last.new_status == OrderStatus.DELIVERED
        assert last.initiator == Initiator.COURIER
        # courier_user_id в снимке — users.id курьера (notify), не couriers.id
        assert last.order.courier_id == seeded["ivan_profile"]
        assert last.order.courier_user_id == seeded["ivan_uid"]

    def test_skip_transition_409(self, client, seeded):
        """Пропуск перехода (assigned → in_transit) — 409."""
        oid = seed_order(client_id=seeded["maria_uid"],
                         courier_id=seeded["ivan_profile"], status="assigned")
        r = _status(client, seeded["ivan"]["access_token"], oid, "in_transit")
        assert r.status_code == 409
        body = r.json()
        assert body["code"] == "invalid_transition"
        assert body["current_status"] == "assigned"

    def test_foreign_order_404(self, client, seeded):
        oid = seed_order(client_id=seeded["maria_uid"],
                         courier_id=seeded["petr_profile"], status="assigned")
        r = _status(client, seeded["ivan"]["access_token"], oid, "picked_up")
        assert r.status_code == 404

    def test_client_role_403(self, client, seeded):
        oid = seed_order(client_id=seeded["maria_uid"],
                         courier_id=seeded["ivan_profile"], status="assigned")
        r = _status(client, seeded["maria"]["access_token"], oid, "picked_up")
        assert r.status_code == 403

    def test_no_token_401(self, client, seeded):
        oid = seed_order(client_id=seeded["maria_uid"],
                         courier_id=seeded["ivan_profile"], status="assigned")
        r = client.post(f"/v1/couriers/orders/{oid}/status",
                        json={"target_status": "picked_up"})
        assert r.status_code == 401


class TestCourierRefuse:
    def test_refuse_returns_order_to_created(self, client, seeded):
        """Отказ: заказ → «Создан», курьер сброшен, событие order.released."""
        oid = seed_order(client_id=seeded["maria_uid"],
                         courier_id=seeded["ivan_profile"], status="assigned")
        r = _refuse(client, seeded["ivan"]["access_token"], oid)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "created"

        orders, history, outbox = db_snapshot()
        order = next(o for o in orders if o.id == oid)
        assert order.status == OrderStatus.CREATED
        assert order.courier_id is None  # вернулся в очередь назначений

        h = next(x for x in history if x.order_id == oid)
        assert h.to_status == OrderStatus.CREATED
        assert h.initiator == Initiator.COURIER  # отказ курьера — инициатор курьер
        assert h.initiator_id == seeded["ivan_uid"]
        assert h.reason == "Сломалась машина"

        released = [row for row in outbox if row.event_type == "order.released"]
        assert len(released) == 1
        payload = EventEnvelope.model_validate(released[0].payload).parse()
        assert isinstance(payload, OrderReleased)
        assert payload.previous_courier_id == seeded["ivan_profile"]
        # previous_courier_user_id — users.id снимаемого курьера (notify),
        # не путать с previous_courier_id (couriers.id)
        assert payload.previous_courier_user_id == seeded["ivan_uid"]
        # initiator=courier — notify не шлёт уведомление о снятии самому
        # отказавшемуся курьеру (см. planner: initiator != "courier")
        assert payload.initiator == Initiator.COURIER
        assert payload.reason == "Сломалась машина"
        assert payload.order.status == OrderStatus.CREATED
        assert payload.order.courier_id is None      # курьера уже нет
        assert payload.order.courier_user_id is None  # и его users.id тоже

    def test_refuse_after_pickup_409(self, client, seeded):
        """После «Забран» отказ невозможен — посылка уже у курьера."""
        oid = seed_order(client_id=seeded["maria_uid"],
                         courier_id=seeded["ivan_profile"], status="picked_up")
        r = _refuse(client, seeded["ivan"]["access_token"], oid)
        assert r.status_code == 409
        assert r.json()["code"] == "order_not_refusable"

    def test_refuse_foreign_order_404(self, client, seeded):
        oid = seed_order(client_id=seeded["maria_uid"],
                         courier_id=seeded["petr_profile"], status="assigned")
        r = _refuse(client, seeded["ivan"]["access_token"], oid)
        assert r.status_code == 404

    def test_refuse_then_reassign(self, client, seeded):
        """Отказ → заказ снова назначаем (полный цикл «отказ → переназначение»)."""
        oid = seed_order(client_id=seeded["maria_uid"],
                         courier_id=seeded["ivan_profile"], status="assigned")
        _refuse(client, seeded["ivan"]["access_token"], oid, reason="Не успеваю")

        r = client.post(f"/internal/orders/{oid}/assign",
                        json={"courier_id": seeded["petr_profile"], "initiator": "system"})
        assert r.status_code == 200
        assert r.json() == {"order_id": oid, "status": "assigned"}

    def test_refuse_pending_courier_403(self, client, seeded):
        """Репорт Паши: неотклонённая заявка ('pending') не попадает и на
        мутации заказов — 403 guard-а, а не «профиль не найден»."""
        oleg = register(client, "Олег", "oleg@example.com", "+79117770003", "courier")
        oid = seed_order(client_id=seeded["maria_uid"],
                         courier_id=seeded["ivan_profile"], status="assigned")
        r = _refuse(client, oleg["access_token"], oid)
        assert r.status_code == 403
        assert "not approved" in r.json()["detail"]
