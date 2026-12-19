"""Ручное переназначение заказа (задача 12): created/assigned → новый курьер,
auto_assign_disabled (ФТ-44), контракты ошибок 404/409, атомарность."""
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
def reassign_env(client):
    """Админ, клиент, два курьера на смене и один «Не на смене», заказы."""
    admin = register(client, "Админ", "admin@example.com", "+79117770002", "admin")
    client_user = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    courier_a = register(client, "Иван", "ivan@example.com", "+79117770003", "courier")
    courier_b = register(client, "Пётр", "petr@example.com", "+79117770004", "courier")
    courier_off = register(client, "Сид", "sid@example.com", "+79117770005", "courier")
    courier_full = register(client, "Гриша", "grisha@example.com", "+79117770006", "courier")

    client_uid = user_id_of(client_user["access_token"])
    admin_uid = user_id_of(admin["access_token"])
    pa = seed_courier_profile(user_id_of(courier_a["access_token"]), shift="free")
    pb = seed_courier_profile(user_id_of(courier_b["access_token"]), shift="free")
    seed_courier_profile(user_id_of(courier_off["access_token"]), shift="off")
    pf = seed_courier_profile(user_id_of(courier_full["access_token"]),
                              shift="free", max_active=1)
    # Гриша уже занял свой лимит (max_active=1).
    seed_order(client_id=client_uid, courier_id=pf, status="assigned")

    o_created = seed_order(client_id=client_uid, status="created")
    o_assigned = seed_order(client_id=client_uid, courier_id=pa, status="assigned")
    o_picked = seed_order(client_id=client_uid, courier_id=pa, status="picked_up")

    return {
        "admin": admin, "client": client_user,
        "courier_a": courier_a, "courier_b": courier_b,
        "courier_off": courier_off, "courier_full": courier_full,
        "pa": pa, "pb": pb, "pf": pf,
        "o_created": o_created, "o_assigned": o_assigned, "o_picked": o_picked,
        "admin_uid": admin_uid, "client_uid": client_uid,
    }


class TestReassign:

    def test_from_created(self, client, reassign_env):
        s = reassign_env
        r = client.post(f"/v1/admin/orders/{s['o_created']}/reassign",
                        headers=bearer(s["admin"]["access_token"]),
                        json={"new_courier_id": s["pb"],
                              "reason": "Ручное назначение"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "assigned"
        assert body["courier_id"] == s["pb"]
        assert body["previous_courier_id"] is None
        # ФТ-44: после ручного выбора автоназначение заказ не трогает.
        assert body["auto_assign_disabled"] is True

        # Журнал: ORM-сид не пишет историю — появляется только admin-переход.
        _, history, outbox = db_snapshot()
        rows = [h for h in history if h.order_id == s["o_created"]]
        assert [(h.from_status.value, h.to_status.value, h.initiator.value) for h in rows] \
            == [("created", "assigned", "admin")]
        events = [read_event(e) for e in outbox if e.event_type == "order.assigned"]
        assert len(events) == 1
        _, payload = events[0]
        assert payload["initiator"] == "admin"
        assert payload["courier_id"] == s["pb"]
        assert payload["order"]["auto_assign_disabled"] is True

    def test_from_assigned(self, client, reassign_env):
        s = reassign_env
        r = client.post(f"/v1/admin/orders/{s['o_assigned']}/reassign",
                        headers=bearer(s["admin"]["access_token"]),
                        json={"new_courier_id": s["pb"],
                              "reason": "Курьер не выходит на связь"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "assigned"
        assert body["courier_id"] == s["pb"]
        assert body["previous_courier_id"] == s["pa"]

        # Журнал: обе записи одной транзакцией с инициатором admin
        # (ORM-сид истории не пишет — только два перехода переназначения).
        _, history, outbox = db_snapshot()
        rows = [h for h in history if h.order_id == s["o_assigned"]]
        transitions = [(h.from_status.value, h.to_status.value, h.initiator.value)
                       for h in rows]
        assert transitions == [
            ("assigned", "created", "admin"),    # снятие старого
            ("created", "assigned", "admin"),    # назначение новому
        ]

        # События: released (old, initiator=admin, reason) + assigned (new).
        released = [read_event(e) for e in outbox if e.event_type == "order.released"]
        assigned = [read_event(e) for e in outbox if e.event_type == "order.assigned"]
        assert len(released) == 1 and len(assigned) == 1
        _, rel_payload = released[0]
        assert rel_payload["previous_courier_id"] == s["pa"]
        assert rel_payload["initiator"] == "admin"
        assert "не выходит на связь" in rel_payload["reason"]
        _, asg_payload = assigned[0]
        assert asg_payload["courier_id"] == s["pb"]

    def test_reassigned_order_not_in_pending_queue(self, client, reassign_env):
        """ФТ-44/НЭ7: auto_assign_disabled выкидывает заказ из очереди dispatch."""
        s = reassign_env
        r = client.get("/internal/orders/pending")
        assert s["o_created"] in [o["order_id"] for o in r.json()]

        client.post(f"/v1/admin/orders/{s['o_created']}/reassign",
                    headers=bearer(s["admin"]["access_token"]),
                    json={"new_courier_id": s["pb"], "reason": "Срочно"})
        r2 = client.get("/internal/orders/pending")
        assert s["o_created"] not in [o["order_id"] for o in r2.json()]

    def test_reassign_updates_shift_of_both(self, client, reassign_env):
        """Пересчёт смен: снятый освобождает слот, новый занимает."""
        s = reassign_env
        # Лимит у обоих 10 — смены не меняются, но счётчик active у нового +1.
        from sqlalchemy import select

        from app.db.session import AsyncSessionLocal
        from app.db import models

        client.post(f"/v1/admin/orders/{s['o_assigned']}/reassign",
                    headers=bearer(s["admin"]["access_token"]),
                    json={"new_courier_id": s["pb"], "reason": "Проверка"})

        async def shifts():
            async with AsyncSessionLocal() as sess:
                rows = (await sess.execute(
                    select(models.Courier.id, models.Courier.shift_status)
                )).all()
                return {cid: st.value for cid, st in rows}

        import asyncio
        result = asyncio.run(shifts())
        assert result[s["pa"]] == "free"
        assert result[s["pb"]] == "free"

    def test_same_courier_409(self, client, reassign_env):
        s = reassign_env
        r = client.post(f"/v1/admin/orders/{s['o_assigned']}/reassign",
                        headers=bearer(s["admin"]["access_token"]),
                        json={"new_courier_id": s["pa"], "reason": "В себя"})
        assert r.status_code == 409
        assert r.json()["code"] == "same_courier"

    def test_picked_up_not_reassignable_409(self, client, reassign_env):
        s = reassign_env
        r = client.post(f"/v1/admin/orders/{s['o_picked']}/reassign",
                        headers=bearer(s["admin"]["access_token"]),
                        json={"new_courier_id": s["pb"], "reason": "Поздно"})
        assert r.status_code == 409
        body = r.json()
        assert body["code"] == "order_not_reassignable"
        assert body["current_status"] == "picked_up"

    def test_courier_not_found_404(self, client, reassign_env):
        s = reassign_env
        r = client.post(f"/v1/admin/orders/{s['o_created']}/reassign",
                        headers=bearer(s["admin"]["access_token"]),
                        json={"new_courier_id": 99999, "reason": "Нет такого"})
        assert r.status_code == 404
        assert r.json()["detail"] == "Courier not found"

    def test_courier_off_shift_409(self, client, reassign_env):
        """Переназначить курьеру «Не на смене» нельзя — 409 courier_off_shift."""
        s = reassign_env
        from app.db.session import AsyncSessionLocal
        from app.db import models
        from sqlalchemy import select

        sid_uid = user_id_of(s["courier_off"]["access_token"])

        async def fetch():
            async with AsyncSessionLocal() as sess:
                return (await sess.execute(
                    select(models.Courier.id).where(
                        models.Courier.user_id == sid_uid)
                )).scalar_one()

        import asyncio
        profile_id = asyncio.run(fetch())
        r = client.post(f"/v1/admin/orders/{s['o_created']}/reassign",
                        headers=bearer(s["admin"]["access_token"]),
                        json={"new_courier_id": profile_id, "reason": "Off"})
        assert r.status_code == 409
        assert r.json()["code"] == "courier_off_shift"

    def test_courier_limit_reached_409(self, client, reassign_env):
        s = reassign_env
        r = client.post(f"/v1/admin/orders/{s['o_created']}/reassign",
                        headers=bearer(s["admin"]["access_token"]),
                        json={"new_courier_id": s["pf"], "reason": "Лимит"})
        assert r.status_code == 409
        assert r.json()["code"] == "courier_limit_reached"

    def test_order_not_found_404(self, client, reassign_env):
        s = reassign_env
        r = client.post("/v1/admin/orders/99999/reassign",
                        headers=bearer(s["admin"]["access_token"]),
                        json={"new_courier_id": s["pb"], "reason": "Нет"})
        assert r.status_code == 404

    def test_roles_and_auth(self, client, reassign_env):
        s = reassign_env
        payload = {"new_courier_id": s["pb"], "reason": "Проверка прав"}
        assert client.post(
            f"/v1/admin/orders/{s['o_created']}/reassign", json=payload
        ).status_code == 401
        r = client.post(f"/v1/admin/orders/{s['o_created']}/reassign",
                        headers=bearer(s["client"]["access_token"]), json=payload)
        assert r.status_code == 403
        r2 = client.post(f"/v1/admin/orders/{s['o_created']}/reassign",
                         headers=bearer(s["courier_a"]["access_token"]), json=payload)
        assert r2.status_code == 403
