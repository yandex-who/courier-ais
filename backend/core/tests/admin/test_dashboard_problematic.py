"""Дашборд и «проблемные заказы» (задача 13): корректные числа на
seed-данных, все три вида причин, НЭ8 (тестовые не считаются)."""
from datetime import datetime, timedelta, timezone

import pytest

from tests.admin.conftest import (
    bearer,
    hours_ago,
    register,
    seed_courier_profile,
    seed_history,
    seed_order,
    seed_partner,
    user_id_of,
)


@pytest.fixture()
def board(client):
    """Набор для дашборда: 5 курьеров (free/busy/ending/off/заблокированный),
    заявка курьера, партнёр-заявка, заказы во всех статусах + is_test."""
    admin = register(client, "Админ", "admin@example.com", "+79117770002", "admin")
    client_user = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    courier_free = register(client, "Иван", "ivan@example.com", "+79117770003", "courier")
    courier_busy = register(client, "Пётр", "petr@example.com", "+79117770004", "courier")
    courier_ending = register(client, "Лиза", "liza@example.com", "+79117770008", "courier")
    courier_off = register(client, "Сид", "sid@example.com", "+79117770005", "courier")
    courier_blocked = register(client, "Гриша", "grisha@example.com", "+79117770006", "courier")
    pending_courier = register(client, "Олег", "oleg@example.com", "+79117770007", "courier")

    client_uid = user_id_of(client_user["access_token"])
    free_profile = seed_courier_profile(user_id_of(courier_free["access_token"]), shift="free")
    busy_profile = seed_courier_profile(user_id_of(courier_busy["access_token"]), shift="busy")
    ending_profile = seed_courier_profile(user_id_of(courier_ending["access_token"]), shift="ending")
    seed_courier_profile(user_id_of(courier_off["access_token"]), shift="off")
    blocked_profile = seed_courier_profile(user_id_of(courier_blocked["access_token"]), shift="free")
    # Гриша заблокирован админом: свободным на дашборде быть не должен.
    from app.db.session import AsyncSessionLocal
    from app.db import models

    async def block_grisha():
        async with AsyncSessionLocal() as s:
            user = await s.get(models.User, user_id_of(courier_blocked["access_token"]))
            user.status = "blocked"
            await s.commit()

    import asyncio
    asyncio.run(block_grisha())
    seed_partner(status="pending")

    o_created = seed_order(client_id=client_uid, status="created")
    o_assigned = seed_order(client_id=client_uid, courier_id=free_profile, status="assigned")
    o_picked = seed_order(client_id=client_uid, courier_id=busy_profile, status="picked_up")
    o_transit = seed_order(client_id=client_uid, courier_id=busy_profile, status="in_transit")
    o_delivered = seed_order(client_id=client_uid, status="delivered")
    o_cancelled = seed_order(client_id=client_uid, status="cancelled")
    seed_order(client_id=client_uid, status="created", is_test=True)  # НЭ8: не считается

    # Доставлен через 40 минут: журнал с явным временем перехода.
    seed_history(o_delivered, "delivered", from_status="in_transit",
                 initiator="courier", created_at=hours_ago(1) + timedelta(minutes=40))

    async def set_created():
        async with AsyncSessionLocal() as s:
            order = await s.get(models.Order, o_delivered)
            order.created_at = hours_ago(1)
            await s.commit()

    asyncio.run(set_created())

    return {
        "admin": admin, "client": client_user,
        "free_profile": free_profile, "busy_profile": busy_profile,
        "ending_profile": ending_profile,
        "blocked_profile": blocked_profile, "pending_courier": pending_courier,
        "orders": [o_created, o_assigned, o_picked, o_transit, o_delivered, o_cancelled],
        "o_created": o_created, "o_assigned": o_assigned,
        "o_picked": o_picked, "o_transit": o_transit,
        "o_delivered": o_delivered, "o_cancelled": o_cancelled,
        "client_uid": client_uid,
    }


class TestDashboard:

    def test_counts(self, client, board, positions):
        positions.fresh = {board["free_profile"], board["busy_profile"]}
        r = client.get("/v1/admin/dashboard",
                       headers=bearer(board["admin"]["access_token"]))
        assert r.status_code == 200, r.text
        body = r.json()
        # created+assigned+picked_up+in_transit = 4 (is_test не в счёте).
        assert body["orders_active"] == 4
        assert body["orders_in_transit"] == 1
        assert body["orders_delivered"] == 1
        # free/busy/ending/off — только «Активные»: заблокированный Гриша не считается.
        assert body["couriers_free"] == 1
        assert body["couriers_busy"] == 1
        assert body["couriers_ending"] == 1
        assert body["couriers_off"] == 1
        # Заявка курьера (Олег, 'pending') + партнёр в pending.
        assert body["pending_moderation"] == 2
        # Все в работе со свежим гео — проблемных нет.
        assert body["problematic_orders"] == 0
        # Средняя доставка по «Доставлен»: 40 минут.
        assert body["avg_delivery_minutes"] == 40.0

    def test_roles(self, client, board):
        assert client.get("/v1/admin/dashboard").status_code == 401
        r = client.get("/v1/admin/dashboard",
                       headers=bearer(board["client"]["access_token"]))
        assert r.status_code == 403


class TestProblematic:

    def test_stale_created_without_courier(self, client, board, positions):
        """«Создан» > 15 минут без курьера — проблемный (no_courier)."""
        positions.fresh = {board["free_profile"], board["busy_profile"]}
        # o_created «свежий» — не проблемный.
        r = client.get("/v1/admin/orders/problematic",
                       headers=bearer(board["admin"]["access_token"]))
        assert r.status_code == 200
        assert r.json()["total"] == 0

        # Заказ, созданный 20 минут назад, — проблемный.
        stale = seed_order(client_id=board["client_uid"], status="created",
                           created_at=datetime.now(timezone.utc) - timedelta(minutes=20))
        r2 = client.get("/v1/admin/orders/problematic",
                        headers=bearer(board["admin"]["access_token"]))
        body = r2.json()
        assert body["total"] == 1
        item = body["items"][0]
        assert item["id"] == stale
        assert item["reasons"] == ["no_courier"]
        assert item["age_minutes"] >= 20

    def test_expected_at_overdue(self, client, board, positions):
        """Просроченное ожидаемое время — problematic (expected_at_overdue)."""
        positions.fresh = {board["free_profile"], board["busy_profile"]}
        overdue = seed_order(client_id=board["client_uid"],
                             courier_id=board["free_profile"],
                             status="assigned", expected_at=hours_ago(1))
        future = seed_order(client_id=board["client_uid"], status="created",
                             expected_at=datetime.now(timezone.utc) + timedelta(hours=1))

        r = client.get("/v1/admin/orders/problematic",
                       headers=bearer(board["admin"]["access_token"]))
        body = r.json()
        reasons = {it["id"]: it["reasons"] for it in body["items"]}
        assert reasons[overdue] == ["expected_at_overdue"]
        assert future not in reasons

    def test_no_courier_geo(self, client, board, positions):
        """Нет свежего гео у курьера «в пути» — problematic (no_courier_geo)."""
        # o_transit закреплён за busy_profile; свежей точки у него нет.
        positions.fresh = {board["free_profile"]}
        r = client.get("/v1/admin/orders/problematic",
                       headers=bearer(board["admin"]["access_token"]))
        body = r.json()
        reasons = {it["id"]: it["reasons"] for it in body["items"]}
        # assigned за free_profile (свежая точка есть) — не проблемный;
        # picked_up и in_transit за busy_profile (точка протухла) — проблемные.
        assert body["total"] == 2
        assert set(reasons[board["o_transit"]]) == {"no_courier_geo"}
        assert set(reasons[board["o_picked"]]) == {"no_courier_geo"}
        assert board["o_assigned"] not in reasons

    def test_test_orders_never_problematic(self, client, board, positions):
        """НЭ8: тестовый заказ (даже старый и без курьера) — не проблемный."""
        positions.fresh = set()
        seed_order(client_id=board["client_uid"], status="created", is_test=True,
                   created_at=datetime.now(timezone.utc) - timedelta(minutes=30))
        r = client.get("/v1/admin/orders/problematic",
                       headers=bearer(board["admin"]["access_token"]))
        ids = [it["id"] for it in r.json()["items"]]
        # Только реальные заказы в работе (без свежего гео) могли попасть.
        assert set(ids) <= set(board["orders"])

    def test_dashboard_problematic_matches_list(self, client, board, positions):
        """Число на дашборде = длина списка — расчёт один и тот же."""
        positions.fresh = set()  # у всех «в работе» нет свежего гео
        d = client.get("/v1/admin/dashboard",
                       headers=bearer(board["admin"]["access_token"])).json()
        p = client.get("/v1/admin/orders/problematic",
                       headers=bearer(board["admin"]["access_token"])).json()
        # Все три заказа в работе (assigned/picked_up/in_transit) без свежего гео.
        assert d["problematic_orders"] == p["total"] == 3

    def test_roles(self, client, board):
        assert client.get("/v1/admin/orders/problematic").status_code == 401
        r = client.get("/v1/admin/orders/problematic",
                       headers=bearer(board["client"]["access_token"]))
        assert r.status_code == 403
