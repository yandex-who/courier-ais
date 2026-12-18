"""Расчётный эндпойнт /v1/orders/quote: предпросмотр цены/ETA для мобильной
формы нового заказа (задача Паши, блок 2). Без записи в БД.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.orders.conftest import DROPOFF, PARCEL, PICKUP, RECIPIENT, bearer, register


@pytest.fixture()
def users(client: TestClient):
    return {
        "client": register(client, "Мария", "maria@example.com", "+79117770001", "client"),
        "courier": register(client, "Иван", "ivan@example.com", "+79111234567", "courier"),
    }


class TestQuote:
    def test_quote_matches_create_price(self, client, users):
        """Цена предпросмотра равна цене в ответе создания того же заказа."""
        token = users["client"]["access_token"]
        quote = client.post(
            "/v1/orders/quote",
            json={"pickup": PICKUP, "dropoff": DROPOFF, "parcel": PARCEL},
            headers=bearer(token),
        )
        assert quote.status_code == 200, quote.text
        q = quote.json()
        assert q["size"] == "M"
        assert q["price_rub"] > 0
        assert q["distance_km"] > 0
        assert q["eta_minutes"] >= 1

        created = client.post(
            "/v1/orders",
            json={"pickup": PICKUP, "dropoff": DROPOFF, "parcel": PARCEL,
                  "recipient": RECIPIENT},
            headers=bearer(token),
        )
        assert created.status_code == 201
        assert created.json()["price_rub"] == q["price_rub"]

    def test_quote_writes_nothing(self, client, users):
        from tests.orders.conftest import db_snapshot
        client.post(
            "/v1/orders/quote",
            json={"pickup": PICKUP, "dropoff": DROPOFF, "parcel": PARCEL},
            headers=bearer(users["client"]["access_token"]),
        )
        orders, history, outbox = db_snapshot()
        assert orders == [] and history == [] and outbox == []

    def test_quote_size_changes_price(self, client, users):
        token = users["client"]["access_token"]
        small = client.post("/v1/orders/quote",
                            json={"pickup": PICKUP, "dropoff": DROPOFF, "parcel": {"weight_kg": 1.0, "size": "S"}},
                            headers=bearer(token)).json()
        big = client.post("/v1/orders/quote",
                          json={"pickup": PICKUP, "dropoff": DROPOFF, "parcel": {"weight_kg": 1.0, "size": "L"}},
                          headers=bearer(token)).json()
        assert small["price_rub"] < big["price_rub"]

    def test_courier_role_forbidden(self, client, users):
        r = client.post(
            "/v1/orders/quote",
            json={"pickup": PICKUP, "dropoff": DROPOFF, "parcel": PARCEL},
            headers=bearer(users["courier"]["access_token"]),
        )
        assert r.status_code == 403

    def test_no_token_401(self, client, users):
        r = client.post("/v1/orders/quote",
                        json={"pickup": PICKUP, "dropoff": DROPOFF, "parcel": PARCEL})
        assert r.status_code == 401

    def test_bad_payload_422(self, client, users):
        r = client.post(
            "/v1/orders/quote",
            json={"pickup": PICKUP, "dropoff": DROPOFF, "parcel": {"weight_kg": 99.0, "size": "M"}},
            headers=bearer(users["client"]["access_token"]),
        )
        assert r.status_code == 422
