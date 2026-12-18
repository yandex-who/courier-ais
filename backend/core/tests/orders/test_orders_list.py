"""Список заказов (M3, задача 6): активные/история, фильтр статуса,
пагинация и проверка прав «клиент видит только свои» (в service-слое).
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.orders.conftest import bearer, register, seed_order, user_id_of


@pytest.fixture()
def seeded(client: TestClient):
    maria = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    oleg = register(client, "Олег", "oleg@example.com", "+79117770002", "client")
    courier = register(client, "Иван", "ivan@example.com", "+79111234567", "courier")
    admin = register(client, "Админ", "admin@example.com", "+79117770003", "admin")

    maria_uid = user_id_of(maria["access_token"])
    oleg_uid = user_id_of(oleg["access_token"])

    # Заказы Марии: 2 активных + 2 в истории.
    m1 = seed_order(client_id=maria_uid, status="created")
    m2 = seed_order(client_id=maria_uid, status="in_transit")
    m3 = seed_order(client_id=maria_uid, status="delivered")
    m4 = seed_order(client_id=maria_uid, status="cancelled")
    # Чужой заказ — Марии не виден.
    seed_order(client_id=oleg_uid, status="created")

    return {
        "maria": maria, "oleg": oleg, "courier": courier, "admin": admin,
        "maria_orders": [m1, m2, m3, m4],
    }


class TestOrderList:
    def test_client_sees_only_own_orders(self, client, seeded):
        r = client.get("/v1/orders",
                       headers=bearer(seeded["maria"]["access_token"]))
        assert r.status_code == 200
        body = r.json()
        ids = [it["id"] for it in body["items"]]
        assert ids == sorted(seeded["maria_orders"], reverse=True)  # новые сверху
        assert body["total"] == 4

    def test_scope_active(self, client, seeded):
        r = client.get("/v1/orders?scope=active",
                       headers=bearer(seeded["maria"]["access_token"]))
        assert r.status_code == 200
        statuses = [it["status"] for it in r.json()["items"]]
        assert set(statuses) == {"created", "in_transit"}

    def test_scope_history(self, client, seeded):
        r = client.get("/v1/orders?scope=history",
                       headers=bearer(seeded["maria"]["access_token"]))
        assert r.status_code == 200
        statuses = [it["status"] for it in r.json()["items"]]
        assert set(statuses) == {"delivered", "cancelled"}

    def test_status_filter(self, client, seeded):
        r = client.get("/v1/orders?status=in_transit",
                       headers=bearer(seeded["maria"]["access_token"]))
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) == 1
        assert items[0]["status"] == "in_transit"

    def test_short_item_shape(self, client, seeded):
        r = client.get("/v1/orders?scope=active",
                       headers=bearer(seeded["maria"]["access_token"]))
        item = r.json()["items"][0]
        assert set(item.keys()) == {
            "id", "status", "recipient_name", "dropoff_text", "price_rub", "created_at",
        }
        assert item["recipient_name"] == "Анна Петрова"
        assert item["dropoff_text"] == "Невский пр., д. 28"
        assert item["price_rub"] > 0

    def test_pagination(self, client, seeded):
        r = client.get("/v1/orders?page=2&page_size=3",
                       headers=bearer(seeded["maria"]["access_token"]))
        assert r.status_code == 200
        body = r.json()
        assert body["page"] == 2 and body["page_size"] == 3
        assert body["total"] == 4
        assert len(body["items"]) == 1

    def test_admin_sees_all(self, client, seeded):
        r = client.get("/v1/orders",
                       headers=bearer(seeded["admin"]["access_token"]))
        assert r.status_code == 200
        assert r.json()["total"] == 5  # 4 Марии + 1 Олега

    def test_courier_forbidden(self, client, seeded):
        r = client.get("/v1/orders",
                       headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 403

    def test_bad_scope_422(self, client, seeded):
        r = client.get("/v1/orders?scope=wrong",
                       headers=bearer(seeded["maria"]["access_token"]))
        assert r.status_code == 422

    def test_no_token_401(self, client, seeded):
        r = client.get("/v1/orders")
        assert r.status_code == 401
