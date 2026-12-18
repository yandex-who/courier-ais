"""GET /internal/couriers/available (ревью, пункт 1): очередь кандидатов
для автоназначения dispatch — ручки раньше не было вовсе, dispatch получал
404 → GatewayUnavailable → Outcome.NO_DATA, и заказы не назначались.

Проверяем контракт:
- courier_id — core.couriers.id;
- только курьеры на смене (shift_status != off);
- только со свободным лимитом (active_orders < max_active_orders);
- active_orders — заказы assigned / picked_up / in_transit (доставленные
  и отменённые не считаются);
- без JWT (закрытая docker-сеть) и вне OpenAPI (в core.json пути нет).
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.orders.conftest import register, seed_courier_profile, seed_order, user_id_of


@pytest.fixture()
def seeded(client: TestClient):
    """Клиент + четыре курьера с разными сменами и загрузкой."""
    maria = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    maria_uid = user_id_of(maria["access_token"])

    ivan = register(client, "Иван", "ivan@example.com", "+79111234567", "courier")
    petr = register(client, "Пётр", "petr@example.com", "+79119876543", "courier")
    sidor = register(client, "Сидор", "sidor@example.com", "+79117777004", "courier")
    oleg = register(client, "Олег", "oleg@example.com", "+79117770003", "courier")

    ivan_uid = user_id_of(ivan["access_token"])
    petr_uid = user_id_of(petr["access_token"])
    sidor_uid = user_id_of(sidor["access_token"])
    oleg_uid = user_id_of(oleg["access_token"])

    # free, лимит 2, один активный заказ → доступен (active_orders=1)
    ivan_profile = seed_courier_profile(ivan_uid, shift="free", max_active=2)
    # busy, лимит 1, один активный заказ → лимит полон, НЕ доступен
    petr_profile = seed_courier_profile(petr_uid, shift="busy", max_active=1)
    # busy, лимит 3, без заказов → доступен (busy = на смене)
    sidor_profile = seed_courier_profile(sidor_uid, shift="busy", max_active=3)
    # off — вне смены, не рассматривается вовсе
    seed_courier_profile(oleg_uid, shift="off", max_active=3)

    # активный заказ Ивана (в счёт), Пётра (в счёт), доставленный и
    # отменённый Ивану (НЕ в счёт лимита).
    seed_order(client_id=maria_uid, courier_id=ivan_profile, status="assigned")
    seed_order(client_id=maria_uid, courier_id=ivan_profile, status="delivered")
    seed_order(client_id=maria_uid, courier_id=ivan_profile, status="cancelled")
    seed_order(client_id=maria_uid, courier_id=petr_profile, status="in_transit")

    return {
        "maria_uid": maria_uid,
        "ivan": ivan, "petr": petr, "sidor": sidor, "oleg": oleg,
        "ivan_profile": ivan_profile, "petr_profile": petr_profile,
        "sidor_profile": sidor_profile,
    }


class TestCouriersAvailable:
    def test_filters_off_shift_and_limit(self, client, seeded):
        r = client.get("/internal/couriers/available")
        assert r.status_code == 200, r.text

        items = r.json()
        ids = [i["courier_id"] for i in items]
        # Иван (free, 1/2) и Сидор (busy, 0/3) — доступны и отсортированы
        # по возрастанию id; Пётр — на пределе, Олег — off.
        assert ids == [seeded["ivan_profile"], seeded["sidor_profile"]]

        by_id = {i["courier_id"]: i for i in items}
        assert by_id[seeded["ivan_profile"]] == {
            "courier_id": seeded["ivan_profile"],
            "shift_status": "free",
            "active_orders": 1,  # delivered/cancelled не в счёт
            "max_active_orders": 2,
        }
        assert by_id[seeded["sidor_profile"]]["active_orders"] == 0
        assert by_id[seeded["sidor_profile"]]["shift_status"] == "busy"

    def test_active_orders_counts_only_active_statuses(self, client, seeded):
        """assigned/picked_up/in_transit — в счёт; delivered/cancelled — нет."""
        # У Ивана (лимит 2) уже один assigned: добавляем picked_up и
        # in_transit — станет 3/2, курьер выпадает из available.
        seed_order(client_id=seeded["maria_uid"],
                   courier_id=seeded["ivan_profile"], status="picked_up")
        seed_order(client_id=seeded["maria_uid"],
                   courier_id=seeded["ivan_profile"], status="in_transit")

        r = client.get("/internal/couriers/available")
        ids = [i["courier_id"] for i in r.json()]
        assert seeded["ivan_profile"] not in ids  # 3 активных при лимите 2
        assert seeded["sidor_profile"] in ids

    def test_empty_list_when_only_off_couriers(self, client):
        """Пустой список — штатный ответ: курьеров на смене нет вовсе,
        dispatch получит [] → Outcome.NO_COURIER (не NO_DATA и не ошибку)."""
        courier = register(client, "Егор", "egor@example.com",
                          "+79117777005", "courier")
        seed_courier_profile(user_id_of(courier["access_token"]), shift="off")

        r = client.get("/internal/couriers/available")
        assert r.status_code == 200
        assert r.json() == []

    def test_works_without_jwt(self, client, seeded):
        """Внутренняя ручка: токена нет — и не нужно (закрытая сеть)."""
        r = client.get("/internal/couriers/available")  # без Authorization
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_hidden_from_openapi_schema(self, client):
        """include_in_schema=False: в core.json пути /internal/* нет —
        mobile генерирует типы только из публичного API."""
        schema = client.get("/openapi.json").json()
        assert "/internal/couriers/available" not in schema["paths"]
        assert all(not p.startswith("/internal") for p in schema["paths"])

    def test_shift_end_removes_courier_from_available(self, client, seeded):
        """Живой цикл: курьер закрыл смену — автоназначение его не видит."""
        from tests.orders.conftest import bearer

        r = client.post("/v1/couriers/shift/end",
                        headers=bearer(seeded["ivan"]["access_token"]))
        assert r.status_code == 200

        ids = [i["courier_id"] for i in client.get("/internal/couriers/available").json()]
        assert seeded["ivan_profile"] not in ids
        assert seeded["sidor_profile"] in ids
