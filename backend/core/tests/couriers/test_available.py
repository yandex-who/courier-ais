"""GET /internal/couriers/available (ревью, пункт 1): очередь кандидатов
для автоназначения dispatch — ручки раньше не было вовсе, dispatch получал
404 → GatewayUnavailable → Outcome.NO_DATA, и заказы не назначались.

Проверяем контракт:
- courier_id — core.couriers.id;
- только курьеры-кандидаты (shift_status в free/busy — ending и off новых
  заказов не получают, репорт Макара);
- только со свободным лимитом (active_orders < max_active_orders);
- active_orders — заказы assigned / picked_up / in_transit (доставленные
  и отменённые не считаются);
- только с пользователем «Активна» (заблокированный курьер не кандидат);
- degraded: нет свежей точки в tracking / tracking недоступен → курьер
  остаётся в списке с degraded=true (не 500, не пустой список);
- без JWT (закрытая docker-сеть) и вне OpenAPI (в core.json пути нет).
"""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.orders.conftest import register, seed_courier_profile, seed_order, user_id_of


@pytest.fixture()
def seeded(client: TestClient):
    """Клиент + пять курьеров с разными сменами и загрузкой."""
    maria = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    maria_uid = user_id_of(maria["access_token"])

    ivan = register(client, "Иван", "ivan@example.com", "+79111234567", "courier")
    petr = register(client, "Пётр", "petr@example.com", "+79119876543", "courier")
    sidor = register(client, "Сидор", "sidor@example.com", "+79117777004", "courier")
    oleg = register(client, "Олег", "oleg@example.com", "+79117770003", "courier")
    liza = register(client, "Лиза", "liza@example.com", "+79117777006", "courier")

    ivan_uid = user_id_of(ivan["access_token"])
    petr_uid = user_id_of(petr["access_token"])
    sidor_uid = user_id_of(sidor["access_token"])
    oleg_uid = user_id_of(oleg["access_token"])
    liza_uid = user_id_of(liza["access_token"])

    # free, лимит 2, один активный заказ → доступен (active_orders=1)
    ivan_profile = seed_courier_profile(ivan_uid, shift="free", max_active=2)
    # busy, лимит 1, один активный заказ → лимит полон, НЕ доступен
    petr_profile = seed_courier_profile(petr_uid, shift="busy", max_active=1)
    # busy, лимит 3, без заказов → доступен (busy = на смене)
    sidor_profile = seed_courier_profile(sidor_uid, shift="busy", max_active=3)
    # off — вне смены, не рассматривается вовсе
    seed_courier_profile(oleg_uid, shift="off", max_active=3)
    # ending — «заканчивает смену»: довозит активные, новых НЕ получает
    liza_profile = seed_courier_profile(liza_uid, shift="ending", max_active=3)

    # активный заказ Ивана (в счёт), Пётра (в счёт), доставленный и
    # отменённый Ивану (НЕ в счёт лимита); активный заказ Лизы (ending)
    # не делает её кандидатом, несмотря на свободный слот.
    seed_order(client_id=maria_uid, courier_id=ivan_profile, status="assigned")
    seed_order(client_id=maria_uid, courier_id=ivan_profile, status="delivered")
    seed_order(client_id=maria_uid, courier_id=ivan_profile, status="cancelled")
    seed_order(client_id=maria_uid, courier_id=petr_profile, status="in_transit")
    seed_order(client_id=maria_uid, courier_id=liza_profile, status="in_transit")

    return {
        "maria_uid": maria_uid,
        "ivan": ivan, "petr": petr, "sidor": sidor, "oleg": oleg, "liza": liza,
        "ivan_profile": ivan_profile, "petr_profile": petr_profile,
        "sidor_profile": sidor_profile, "liza_profile": liza_profile,
    }


def _block_user(user_id: int) -> None:
    """Заблокировать пользователя напрямую в БД (как это сделает админ M5)."""
    import asyncio

    async def run():
        from sqlalchemy import update

        from app.db import models
        from app.db.session import AsyncSessionLocal

        async with AsyncSessionLocal() as s:
            await s.execute(
                update(models.User)
                .where(models.User.id == user_id)
                .values(status="blocked")
            )
            await s.commit()

    asyncio.run(run())


class TestCouriersAvailable:
    def test_filters_off_shift_and_limit(self, client, seeded, positions):
        r = client.get("/internal/couriers/available")
        assert r.status_code == 200, r.text

        items = r.json()
        ids = [i["courier_id"] for i in items]
        # Иван (free, 1/2) и Сидор (busy, 0/3) — доступны и отсортированы
        # по возрастанию id; Пётр — на пределе; Олег — off; Лиза — ending
        # (довозит активные, новых не получает — репорт Макара).
        assert ids == [seeded["ivan_profile"], seeded["sidor_profile"]]
        assert seeded["liza_profile"] not in ids

        by_id = {i["courier_id"]: i for i in items}
        assert by_id[seeded["ivan_profile"]] == {
            "courier_id": seeded["ivan_profile"],
            "shift_status": "free",
            "active_orders": 1,  # delivered/cancelled не в счёт
            "max_active_orders": 2,
            "degraded": False,  # tracking подменён: свежая точка есть
        }
        assert by_id[seeded["sidor_profile"]]["active_orders"] == 0
        assert by_id[seeded["sidor_profile"]]["shift_status"] == "busy"

    def test_active_orders_counts_only_active_statuses(self, client, seeded, positions):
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

    def test_empty_list_when_only_off_couriers(self, client, positions):
        """Пустой список — штатный ответ: курьеров на смене нет вовсе,
        dispatch получит [] → Outcome.NO_COURIER (не NO_DATA и не ошибку)."""
        courier = register(client, "Егор", "egor@example.com",
                          "+79117777005", "courier")
        seed_courier_profile(user_id_of(courier["access_token"]), shift="off")

        r = client.get("/internal/couriers/available")
        assert r.status_code == 200
        assert r.json() == []

    def test_works_without_jwt(self, client, seeded, positions):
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

    def test_shift_end_removes_courier_from_available(self, client, seeded, positions):
        """Живой цикл (репорт Макара): у Ивана активный заказ — shift/end
        ставит ending (200), и он сразу выпадает из кандидатов, хотя
        заказ остаётся за ним. Сидор без заказов закрывает смену в off
        сразу — тоже выпадает."""
        from tests.orders.conftest import bearer

        # У Ивана активный заказ: end → ending (200), не 409; курьер
        # перестаёт быть кандидатом, пока не довезёт.
        r = client.post("/v1/couriers/shift/end",
                        headers=bearer(seeded["ivan"]["access_token"]))
        assert r.status_code == 200, r.text
        assert r.json()["shift_status"] == "ending"

        # Сидор без активных заказов закрывает смену сразу (off).
        r = client.post("/v1/couriers/shift/end",
                        headers=bearer(seeded["sidor"]["access_token"]))
        assert r.status_code == 200
        assert r.json()["shift_status"] == "off"

        ids = [i["courier_id"] for i in client.get("/internal/couriers/available").json()]
        assert seeded["sidor_profile"] not in ids  # закрыл смену
        assert seeded["ivan_profile"] not in ids   # ending — не кандидат
        assert seeded["liza_profile"] not in ids   # и сеяный ending тоже


class TestAvailableDegraded:
    """Задача 10: свежие координаты из tracking; недоступность — degraded, не 500."""

    def test_no_fresh_position_marks_degraded(self, client, seeded, positions):
        """Нет свежей точки (TTL истёк) — курьер в списке с degraded=true:
        dispatch сам решает, кого брать (SelectCourier требует позицию)."""
        positions.fresh = {seeded["sidor_profile"]}  # свежая точка только у Сидора

        r = client.get("/internal/couriers/available")
        assert r.status_code == 200, r.text
        by_id = {i["courier_id"]: i for i in r.json()}
        assert by_id[seeded["ivan_profile"]]["degraded"] is True
        assert by_id[seeded["sidor_profile"]]["degraded"] is False

    def test_tracking_down_degrades_not_500(self, client, seeded, positions):
        """Tracking недоступен (сетевая ошибка) — ручка живая: все курьеры
        с degraded=true, статус 200 (задача 10: «не 500»)."""
        positions.error = httpx.ConnectError("tracking is down")

        r = client.get("/internal/couriers/available")
        assert r.status_code == 200, r.text
        items = r.json()
        assert len(items) == 2  # Иван и Сидор — как без tracking
        assert all(i["degraded"] is True for i in items)

    def test_positions_checked_per_courier(self, client, seeded, positions):
        """Клиент tracking опрашивается по каждому кандидату — по одному
        запросу /internal/positions/{id} на курьера (контракт tracking)."""
        client.get("/internal/couriers/available")
        assert set(positions.calls) == {
            seeded["ivan_profile"], seeded["sidor_profile"],
        }


class TestAvailableBlockedUser:
    """Задача 10: кандидат = пользователь «Активна» (заблокированного
    админом курьера автоназначение не видит, пока его не разблокируют)."""

    def test_blocked_courier_excluded(self, client, seeded, positions):
        _block_user(user_id_of(seeded["ivan"]["access_token"]))

        r = client.get("/internal/couriers/available")
        ids = [i["courier_id"] for i in r.json()]
        assert seeded["ivan_profile"] not in ids  # заблокирован — не кандидат
        assert seeded["sidor_profile"] in ids

