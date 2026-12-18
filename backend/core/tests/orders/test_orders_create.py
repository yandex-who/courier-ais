"""Создание заказа (M3, задача 5 плана работ): транзакционность, outbox,
снимок OrderSnapshot и проверка прав.

Ключевые инварианты (критерий «Готово» задачи 5):
    - тест на транзакционность: сбой любой части — в БД НИЧЕГО не остаётся;
    - в outbox ровно ОДНО событие order.created на создание.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from common.enums import Initiator, OrderStatus
from common.event_models import EventEnvelope, OrderCreated

from tests.orders.conftest import (
    DROPOFF,
    PARCEL,
    PICKUP,
    RECIPIENT,
    bearer,
    db_snapshot,
    register,
)


@pytest.fixture()
def client_and_users(client: TestClient):
    """Клиент (владелец заказов), курьер и админ."""
    return {
        "client": register(client, "Мария", "maria@example.com", "+79117770001", "client"),
        "courier": register(client, "Иван", "ivan@example.com", "+79111234567", "courier"),
        "admin": register(client, "Админ", "admin@example.com", "+79117770002", "admin"),
    }


def _create_body(**overrides):
    body = {
        "pickup": PICKUP,
        "dropoff": DROPOFF,
        "parcel": PARCEL,
        "recipient": RECIPIENT,
        "comment": "Позвонить за час",
    }
    body.update(overrides)
    return body


class TestCreateOrder:
    def test_created_via_api(self, client, client_and_users):
        r = client.post("/v1/orders", json=_create_body(),
                        headers=bearer(client_and_users["client"]["access_token"]))
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["status"] == "created"
        assert body["client_id"] is not None
        assert body["courier_id"] is None
        assert body["parcel"]["size"] == "M"
        assert body["pickup"]["text"] == "Лиговский пр., д. 50"
        assert body["price_rub"] > 0

    def test_history_row_and_exactly_one_outbox_event(self, client, client_and_users):
        """Заказ + строка журнала + РОВНО ОДНО событие order.created."""
        tok = client_and_users["client"]["access_token"]
        r = client.post("/v1/orders", json=_create_body(), headers=bearer(tok))
        order_id = r.json()["id"]

        orders, history, outbox = db_snapshot()
        assert [o.id for o in orders] == [order_id]

        # Журнал: null → created, инициатор клиент, initiator_id = users.id.
        assert len(history) == 1
        h = history[0]
        assert h.order_id == order_id
        assert h.from_status is None
        assert h.to_status == OrderStatus.CREATED
        assert h.initiator == Initiator.CLIENT
        assert h.initiator_id is not None

        # Outbox: ровно одно событие, конверт валиден и разбирается контрактом.
        assert len(outbox) == 1
        row = outbox[0]
        assert row.event_type == "order.created"
        assert row.published_at is None  # релей отметит после отправки в RabbitMQ
        envelope = EventEnvelope.model_validate(row.payload)
        assert envelope.producer == "core"
        payload = envelope.parse()
        assert isinstance(payload, OrderCreated)
        assert payload.order.order_id == order_id
        assert payload.order.status == OrderStatus.CREATED
        assert payload.order.source == "client"
        assert payload.order.pickup.text == "Лиговский пр., д. 50"
        assert payload.order.recipient_phone == RECIPIENT["phone"]
        assert payload.order.is_test is False
        # курьера при создании нет — оба идентификатора None (notify тогда
        # создаёт только клиентские уведомления)
        assert payload.order.courier_id is None
        assert payload.order.courier_user_id is None

    def test_transaction_rolls_back_everything_on_failure(self, client, client_and_users, monkeypatch):
        """Сбой записи события — в БД нет ни заказа, ни истории, ни события."""
        tok = client_and_users["client"]["access_token"]

        import app.modules.orders.service as service_module

        def broken_write_event(session, model, envelope):
            raise RuntimeError("outbox write failed")

        monkeypatch.setattr(service_module, "write_event", broken_write_event)

        with TestClient(client.app, raise_server_exceptions=False) as broken_client:
            # Переносим токен в новый клиент (приложение то же).
            r = broken_client.post("/v1/orders", json=_create_body(), headers=bearer(tok))
        assert r.status_code == 500

        orders, history, outbox = db_snapshot()
        assert orders == []
        assert history == []
        assert outbox == []

    def test_only_client_role_can_create(self, client, client_and_users):
        for who in ("courier", "admin"):
            r = client.post(
                "/v1/orders", json=_create_body(),
                headers=bearer(client_and_users[who]["access_token"]),
            )
            assert r.status_code == 403, (who, r.text)

    def test_no_token_401(self, client):
        r = client.post("/v1/orders", json=_create_body())
        assert r.status_code == 401

    @pytest.mark.parametrize("parcel,why", [
        ({"weight_kg": 30.5, "size": "M"}, "вес сверх 30 кг"),
        ({"weight_kg": 0.05, "size": "M"}, "вес меньше 0,1 кг"),
        ({"weight_kg": 2.5, "size": "XL"}, "неизвестный размер"),
    ])
    def test_parcel_validation_422(self, client, client_and_users, parcel, why):
        r = client.post(
            "/v1/orders",
            json=_create_body(parcel=parcel),
            headers=bearer(client_and_users["client"]["access_token"]),
        )
        assert r.status_code == 422, why

    def test_bad_recipient_phone_422(self, client, client_and_users):
        r = client.post(
            "/v1/orders",
            json=_create_body(recipient={"name": "X", "phone": "89111234567"}),
            headers=bearer(client_and_users["client"]["access_token"]),
        )
        assert r.status_code == 422

    def test_out_of_range_coordinates_422(self, client, client_and_users):
        bad = dict(DROPOFF, lat=120.0)
        r = client.post(
            "/v1/orders",
            json=_create_body(dropoff=bad),
            headers=bearer(client_and_users["client"]["access_token"]),
        )
        assert r.status_code == 422
