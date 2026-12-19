"""Модерация заявок курьеров и партнёров (задача 12): списки, approve/reject,
блокировка партнёров, роли (401/403).

После правки регистрации (репорт Паши, план М1) заявка курьера — это
users.status='pending' + профиль core.couriers, созданный той же
транзакцией регистрации. Approve включает пользователя ('active'),
reject — 'rejected' с удалением профиля. Легаси-заявки ('active' без
профиля — созданные до правки) не теряются: видны в списке и одобряются
созданием профиля.
"""
import asyncio

import pytest

from tests.admin.conftest import (
    bearer,
    drop_courier_profile,
    register,
    seed_courier_profile,
    seed_partner,
    user_id_of,
)


def _courier_profile_row(user_id):
    """Профиль курьера из БД (None — профиля нет)."""
    from sqlalchemy import select

    from app.db.session import AsyncSessionLocal
    from app.db import models

    async def run():
        async with AsyncSessionLocal() as s:
            return (
                await s.execute(
                    select(models.Courier).where(models.Courier.user_id == user_id)
                )
            ).scalar_one_or_none()

    return asyncio.run(run())


def _set_user_status(user_id, status):
    """Прямой статус пользователя в БД (как block/unblock админом)."""
    from app.db.session import AsyncSessionLocal
    from app.db import models

    async def run():
        async with AsyncSessionLocal() as s:
            user = await s.get(models.User, user_id)
            user.status = status
            await s.commit()

    asyncio.run(run())


@pytest.fixture()
def seeded(client):
    """Админ + клиент + 2 курьера: Олег — заявка ('pending', профиль создан
    регистрацией), Пётр — одобренный ('active' + профиль). Плюс партнёры."""
    admin = register(client, "Админ", "admin@example.com", "+79117770002", "admin")
    client_user = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    oleg = register(client, "Олег", "oleg@example.com", "+79117770003", "courier")
    petr = register(client, "Пётр", "petr@example.com", "+79117770004", "courier")
    # Пётр одобрен в прошлой итерации: профиль (уже создан регистрацией)
    # включён, пользователь 'active'.
    petr_profile = seed_courier_profile(user_id_of(petr["access_token"]))

    p1 = seed_partner(name="Магазин «Ромашка»", status="pending")
    p2 = seed_partner(name="Кофейня «Зерно»", status="pending", api_key="pk_live_2")
    p3 = seed_partner(name="Служба доставки X", status="active", api_key="pk_live_3")

    return {
        "admin": admin, "client": client_user,
        "oleg": oleg, "petr": petr, "petr_profile": petr_profile,
        "p1": p1, "p2": p2, "p3": p3,
    }


class TestPendingCouriersList:

    def test_pending_application_listed(self, client, seeded):
        """Новая заявка ('pending', профиль есть) видна админу."""
        r = client.get("/v1/admin/couriers/pending",
                       headers=bearer(seeded["admin"]["access_token"]))
        assert r.status_code == 200
        body = r.json()
        ids = [it["user_id"] for it in body["items"]]
        # Олег — заявка; Пётр (одобрен), клиент и админ — нет.
        assert ids == [user_id_of(seeded["oleg"]["access_token"])]
        assert body["total"] == 1
        item = body["items"][0]
        assert item["name"] == "Олег"
        assert item["status"] == "pending"

    def test_legacy_application_listed(self, client, seeded):
        """Легаси-заявка ('active' без профиля — создана до правки
        регистрации) не теряется при деплое: остаётся в списке."""
        legacy = register(client, "Сидор", "sidor@example.com", "+79117777009", "courier")
        legacy_id = user_id_of(legacy["access_token"])
        drop_courier_profile(legacy_id)
        _set_user_status(legacy_id, "active")

        r = client.get("/v1/admin/couriers/pending",
                       headers=bearer(seeded["admin"]["access_token"]))
        assert r.status_code == 200
        body = r.json()
        ids = [it["user_id"] for it in body["items"]]
        assert user_id_of(seeded["oleg"]["access_token"]) in ids  # новая заявка
        assert legacy_id in ids  # легаси-заявка
        legacy_item = next(it for it in body["items"] if it["user_id"] == legacy_id)
        assert legacy_item["status"] == "active"

    def test_no_token_401(self, client, seeded):
        assert client.get("/v1/admin/couriers/pending").status_code == 401

    def test_client_role_403(self, client, seeded):
        r = client.get("/v1/admin/couriers/pending",
                       headers=bearer(seeded["client"]["access_token"]))
        assert r.status_code == 403
        assert r.json()["detail"] == "Admin role required"

    def test_courier_role_403(self, client, seeded):
        r = client.get("/v1/admin/couriers/pending",
                       headers=bearer(seeded["oleg"]["access_token"]))
        assert r.status_code == 403


class TestApproveCourier:

    def test_approve_activates_user_and_opens_routes(self, client, seeded):
        """Одобрение включает пользователя ('active'), профиль остаётся
        тем же, что создала регистрация; смена открывается без
        перелогина (права читаются из БД)."""
        oleg_id = user_id_of(seeded["oleg"]["access_token"])
        profile_before = _courier_profile_row(oleg_id)
        assert profile_before is not None  # профиль уже создан регистрацией

        r = client.post(f"/v1/admin/couriers/{oleg_id}/approve",
                        headers=bearer(seeded["admin"]["access_token"]),
                        json={"note": "Паспорт проверен"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["action"] == "approved"
        assert body["user_status"] == "active"
        assert body["courier_id"] == profile_before.id  # профиль не пересоздаётся

        # Курьер исчезает из списка заявок.
        r2 = client.get("/v1/admin/couriers/pending",
                        headers=bearer(seeded["admin"]["access_token"]))
        assert r2.json()["total"] == 0

        # /me показывает 'active' — приложение выпускает с курьерских экранов.
        me = client.get("/v1/auth/me",
                        headers=bearer(seeded["oleg"]["access_token"]))
        assert me.status_code == 200
        assert me.json()["status"] == "active"

        # Смена открывается тем же токеном (права по БД, не по JWT).
        shift = client.post("/v1/couriers/shift/start",
                            headers=bearer(seeded["oleg"]["access_token"]))
        assert shift.status_code == 200
        assert shift.json()["shift_status"] == "free"

    def test_double_approve_409(self, client, seeded):
        oleg_id = user_id_of(seeded["oleg"]["access_token"])
        h = bearer(seeded["admin"]["access_token"])
        assert client.post(f"/v1/admin/couriers/{oleg_id}/approve", headers=h, json={}).status_code == 200
        r = client.post(f"/v1/admin/couriers/{oleg_id}/approve", headers=h, json={})
        assert r.status_code == 409
        assert r.json()["code"] == "already_approved"

    def test_approve_already_approved_courier_409(self, client, seeded):
        petr_id = user_id_of(seeded["petr"]["access_token"])
        r = client.post(f"/v1/admin/couriers/{petr_id}/approve",
                        headers=bearer(seeded["admin"]["access_token"]), json={})
        assert r.status_code == 409
        assert r.json()["code"] == "already_approved"

    def test_approve_legacy_creates_profile(self, client, seeded):
        """Легаси-заявка ('active' без профиля): approve создаёт профиль —
        прежняя семантика, заявки не теряются при деплое."""
        legacy = register(client, "Сидор", "sidor@example.com", "+79117777009", "courier")
        legacy_id = user_id_of(legacy["access_token"])
        drop_courier_profile(legacy_id)
        _set_user_status(legacy_id, "active")

        r = client.post(f"/v1/admin/couriers/{legacy_id}/approve",
                        headers=bearer(seeded["admin"]["access_token"]), json={})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["user_status"] == "active"
        assert body["courier_id"] is not None
        assert _courier_profile_row(legacy_id) is not None

    def test_approve_blocked_courier_409(self, client, seeded):
        """Заблокированный курьер не одобряется (сначала разблокировка)."""
        gosha = register(client, "Гоша", "gosha@example.com", "+79117777008", "courier")
        gosha_id = user_id_of(gosha["access_token"])
        _set_user_status(gosha_id, "blocked")

        r = client.post(f"/v1/admin/couriers/{gosha_id}/approve",
                        headers=bearer(seeded["admin"]["access_token"]), json={})
        assert r.status_code == 409
        assert r.json()["code"] == "invalid_user_status"

    def test_approve_missing_404(self, client, seeded):
        r = client.post("/v1/admin/couriers/99999/approve",
                        headers=bearer(seeded["admin"]["access_token"]), json={})
        assert r.status_code == 404

    def test_approve_client_409_not_a_courier(self, client, seeded):
        client_id = user_id_of(seeded["client"]["access_token"])
        r = client.post(f"/v1/admin/couriers/{client_id}/approve",
                        headers=bearer(seeded["admin"]["access_token"]), json={})
        assert r.status_code == 409
        assert r.json()["code"] == "not_a_courier"


class TestRejectCourier:

    def test_reject_sets_status_and_drops_profile(self, client, seeded):
        """Reject: 'rejected' + профиля в core.couriers больше нет; заявка
        исчезает из списка."""
        oleg_id = user_id_of(seeded["oleg"]["access_token"])
        assert _courier_profile_row(oleg_id) is not None

        r = client.post(f"/v1/admin/couriers/{oleg_id}/reject",
                        headers=bearer(seeded["admin"]["access_token"]),
                        json={"reason": "Некорректные данные"})
        assert r.status_code == 200
        body = r.json()
        assert body["action"] == "rejected"
        assert body["user_status"] == "rejected"
        assert body["courier_id"] is None
        assert _courier_profile_row(oleg_id) is None  # профиль удалён

        r2 = client.get("/v1/admin/couriers/pending",
                        headers=bearer(seeded["admin"]["access_token"]))
        assert r2.json()["total"] == 0

    def test_rejected_cannot_be_approved(self, client, seeded):
        oleg_id = user_id_of(seeded["oleg"]["access_token"])
        h = bearer(seeded["admin"]["access_token"])
        client.post(f"/v1/admin/couriers/{oleg_id}/reject", headers=h,
                    json={"reason": "Нет"})
        r = client.post(f"/v1/admin/couriers/{oleg_id}/approve", headers=h, json={})
        assert r.status_code == 409
        assert r.json()["code"] == "invalid_user_status"

    def test_reject_approved_courier_409(self, client, seeded):
        petr_id = user_id_of(seeded["petr"]["access_token"])
        r = client.post(f"/v1/admin/couriers/{petr_id}/reject",
                        headers=bearer(seeded["admin"]["access_token"]),
                        json={"reason": "Передумали"})
        assert r.status_code == 409
        assert r.json()["code"] == "already_approved"
        # Профиль одобренного не тронут.
        assert _courier_profile_row(petr_id) is not None

    def test_rejected_courier_blocked_on_routes(self, client, seeded):
        """Отклонённый курьер (токен ещё жив) на курьерские роуты не
        попадает: 403 с точной причиной, не «профиль не найден»."""
        oleg_id = user_id_of(seeded["oleg"]["access_token"])
        client.post(f"/v1/admin/couriers/{oleg_id}/reject",
                    headers=bearer(seeded["admin"]["access_token"]),
                    json={"reason": "Нет"})

        r = client.post("/v1/couriers/shift/start",
                        headers=bearer(seeded["oleg"]["access_token"]))
        assert r.status_code == 403
        assert "rejected" in r.json()["detail"]


class TestPartnersModeration:

    def test_pending_list(self, client, seeded):
        r = client.get("/v1/admin/partners/pending",
                       headers=bearer(seeded["admin"]["access_token"]))
        assert r.status_code == 200
        body = r.json()
        assert {it["partner_id"] for it in body["items"]} == {seeded["p1"], seeded["p2"]}
        assert body["total"] == 2

    def test_approve_partner(self, client, seeded):
        r = client.post(f"/v1/admin/partners/{seeded['p1']}/approve",
                        headers=bearer(seeded["admin"]["access_token"]),
                        json={"note": "Договор подписан"})
        assert r.status_code == 200
        body = r.json()
        assert body == {"partner_id": seeded["p1"], "action": "approved",
                        "partner_status": "active"}
        # Из списка заявок исчез.
        r2 = client.get("/v1/admin/partners/pending",
                        headers=bearer(seeded["admin"]["access_token"]))
        assert r2.json()["total"] == 1

    def test_reject_partner(self, client, seeded):
        r = client.post(f"/v1/admin/partners/{seeded['p2']}/reject",
                        headers=bearer(seeded["admin"]["access_token"]),
                        json={"reason": "Не указан ИНН"})
        assert r.status_code == 200
        assert r.json()["partner_status"] == "rejected"

    def test_approve_active_partner_409(self, client, seeded):
        r = client.post(f"/v1/admin/partners/{seeded['p3']}/approve",
                        headers=bearer(seeded["admin"]["access_token"]), json={})
        assert r.status_code == 409
        assert r.json()["code"] == "invalid_partner_status"

    def test_partner_block_unblock(self, client, seeded):
        h = bearer(seeded["admin"]["access_token"])
        r = client.post(f"/v1/admin/partners/{seeded['p3']}/block", headers=h,
                        json={"reason": "Нарушение лимитов"})
        assert r.status_code == 200
        assert r.json()["partner_status"] == "blocked"

        # Заблокированного нельзя «разблокировать» через approve.
        r2 = client.post(f"/v1/admin/partners/{seeded['p3']}/approve", headers=h, json={})
        assert r2.status_code == 409

        r3 = client.post(f"/v1/admin/partners/{seeded['p3']}/unblock", headers=h,
                         json={"note": "Разобрались"})
        assert r3.status_code == 200
        assert r3.json()["partner_status"] == "active"

    def test_partner_missing_404(self, client, seeded):
        r = client.post("/v1/admin/partners/99999/approve",
                        headers=bearer(seeded["admin"]["access_token"]), json={})
        assert r.status_code == 404

    def test_partners_no_token_401(self, client, seeded):
        assert client.get("/v1/admin/partners/pending").status_code == 401
        assert client.post("/v1/admin/partners/1/approve", json={}).status_code == 401
