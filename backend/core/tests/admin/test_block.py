"""Блокировка/разблокировка пользователей (задача 12): снятие заказов
«Назначен» при блокировке курьера, идемпотентность, статусы 409/404."""
import pytest

from tests.admin.conftest import (
    bearer,
    db_snapshot,
    read_event,
    register,
    seed_courier_profile,
    seed_order,
    user_id_of,
)


@pytest.fixture()
def courier_with_orders(client):
    """Курьер (free) с двумя назначенными, одним «Забран» и одним «В пути»."""
    admin = register(client, "Админ", "admin@example.com", "+79117770002", "admin")
    client_user = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    courier = register(client, "Иван", "ivan@example.com", "+79117770003", "courier")

    courier_uid = user_id_of(courier["access_token"])
    client_uid = user_id_of(client_user["access_token"])
    profile = seed_courier_profile(courier_uid, shift="free")

    o_assigned_1 = seed_order(client_id=client_uid, courier_id=profile, status="assigned")
    o_assigned_2 = seed_order(client_id=client_uid, courier_id=profile, status="assigned")
    o_picked = seed_order(client_id=client_uid, courier_id=profile, status="picked_up")
    o_transit = seed_order(client_id=client_uid, courier_id=profile, status="in_transit")

    return {
        "admin": admin, "client": client_user, "courier": courier,
        "profile": profile, "client_uid": client_uid, "courier_uid": courier_uid,
        "o_assigned_1": o_assigned_1, "o_assigned_2": o_assigned_2,
        "o_picked": o_picked, "o_transit": o_transit,
    }


class TestBlockCourier:

    def test_block_releases_assigned_orders(self, client, courier_with_orders):
        s = courier_with_orders
        before_orders, _, _ = db_snapshot()

        r = client.post(f"/v1/admin/users/{s['courier_uid']}/block",
                        headers=bearer(s["admin"]["access_token"]),
                        json={"reason": "Нарушение правил"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "blocked"
        assert set(body["released_orders"]) == {s["o_assigned_1"], s["o_assigned_2"]}

        # Заказы «Назначен» вернулись в «Создан», курьер снят.
        orders, history, outbox = db_snapshot()
        by_id = {o.id: o for o in orders}
        for oid in (s["o_assigned_1"], s["o_assigned_2"]):
            assert by_id[oid].status.value == "created"
            assert by_id[oid].courier_id is None
        # «Забран»/«В пути» остаются за курьером (посылка у него на руках).
        for oid in (s["o_picked"], s["o_transit"]):
            assert by_id[oid].courier_id == s["profile"]

        # Журнал: assigned → created с инициатором admin и причиной.
        rows = [h for h in history if h.to_status.value == "created"
                and h.order_id in (s["o_assigned_1"], s["o_assigned_2"])]
        assert len(rows) == 2
        for h in rows:
            assert h.initiator.value == "admin"
            assert h.initiator_id == user_id_of(s["admin"]["access_token"])
            assert "Нарушение правил" in h.reason

        # События: order.released по каждому снятому заказу, initiator=admin.
        released = [read_event(e) for e in outbox if e.event_type == "order.released"]
        assert len(released) == 2
        for _, payload in released:
            assert payload["initiator"] == "admin"
            assert payload["previous_courier_id"] == s["profile"]
            assert payload["order"]["courier_id"] is None

    def test_blocked_courier_not_in_available(self, client, courier_with_orders):
        s = courier_with_orders
        # Свежая точка есть — фильтр по гео не мешает проверке статуса.
        from tests.admin.conftest import FakePositions

        from app.modules.couriers.positions import get_positions
        client.app.dependency_overrides[get_positions] = lambda: FakePositions(
            fresh={s["profile"]}
        )
        r = client.get("/internal/couriers/available")
        ids_before = [c["courier_id"] for c in r.json()]

        client.post(f"/v1/admin/users/{s['courier_uid']}/block",
                    headers=bearer(s["admin"]["access_token"]),
                    json={"reason": "Не выходит на связь"})
        r2 = client.get("/internal/couriers/available")
        ids_after = [c["courier_id"] for c in r2.json()]
        assert s["profile"] in ids_before
        assert s["profile"] not in ids_after

    def test_block_idempotent(self, client, courier_with_orders):
        s = courier_with_orders
        h = bearer(s["admin"]["access_token"])
        r1 = client.post(f"/v1/admin/users/{s['courier_uid']}/block", headers=h,
                         json={"reason": "Первый раз"})
        r2 = client.post(f"/v1/admin/users/{s['courier_uid']}/block", headers=h,
                         json={"reason": "Второй раз"})
        assert r1.status_code == 200 and r2.status_code == 200
        assert r2.json()["released_orders"] == []
        # Событий во второй раз не добавилось.
        _, _, outbox = db_snapshot()
        assert len([e for e in outbox if e.event_type == "order.released"]) == 2

    def test_unblock(self, client, courier_with_orders):
        s = courier_with_orders
        h = bearer(s["admin"]["access_token"])
        client.post(f"/v1/admin/users/{s['courier_uid']}/block", headers=h,
                    json={"reason": "Раз"})
        r = client.post(f"/v1/admin/users/{s['courier_uid']}/unblock", headers=h,
                        json={"note": "Разобрались"})
        assert r.status_code == 200
        assert r.json() == {"user_id": s["courier_uid"], "status": "active"}
        # Снова виден в кандидатах автоназначения.
        r2 = client.get("/internal/couriers/available")
        assert s["profile"] in [c["courier_id"] for c in r2.json()]

    def test_unblock_not_blocked_409(self, client, courier_with_orders):
        s = courier_with_orders
        r = client.post(f"/v1/admin/users/{s['courier_uid']}/unblock",
                        headers=bearer(s["admin"]["access_token"]), json={})
        assert r.status_code == 409
        assert r.json()["code"] == "invalid_user_status"


class TestBlockOtherRoles:

    def test_block_client_no_released(self, client, courier_with_orders):
        s = courier_with_orders
        r = client.post(f"/v1/admin/users/{s['client_uid']}/block",
                        headers=bearer(s["admin"]["access_token"]),
                        json={"reason": "Спам"})
        assert r.status_code == 200
        assert r.json()["released_orders"] == []

    def test_block_admin_forbidden(self, client, courier_with_orders):
        s = courier_with_orders
        r = client.post(f"/v1/admin/users/{user_id_of(s['admin']['access_token'])}/block",
                        headers=bearer(s["admin"]["access_token"]),
                        json={"reason": "Сам себя"})
        assert r.status_code == 409
        assert r.json()["code"] == "cannot_block_admin"

    def test_block_missing_404(self, client, courier_with_orders):
        s = courier_with_orders
        r = client.post("/v1/admin/users/99999/block",
                        headers=bearer(s["admin"]["access_token"]),
                        json={"reason": "Нет такого"})
        assert r.status_code == 404

    def test_no_token_401_and_roles_403(self, client, courier_with_orders):
        s = courier_with_orders
        assert client.post(
            f"/v1/admin/users/{s['courier_uid']}/block",
            json={"reason": "Без токена"},
        ).status_code == 401
        r = client.post(f"/v1/admin/users/{s['courier_uid']}/block",
                        headers=bearer(s["courier"]["access_token"]),
                        json={"reason": "Сам"})
        assert r.status_code == 403
        r2 = client.post(f"/v1/admin/users/{s['courier_uid']}/unblock",
                         headers=bearer(s["client"]["access_token"]), json={})
        assert r2.status_code == 403
