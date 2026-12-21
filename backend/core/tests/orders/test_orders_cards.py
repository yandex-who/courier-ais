"""Интеграционные тесты карточки заказа: доступ участников на общем и
курьерском эндпойнтах (сценарии предыдущей итерации + courier_id claim).

Сид-данные: два курьера (у одного профиль), клиент, админ, 4 заказа.
Используют helpers из test_identity_api через fixtures.
"""
import json

import pytest
from fastapi.testclient import TestClient

PICKUP = {"text": "Лиговский пр., д. 50", "lat": 59.92, "lon": 30.36}
DROPOFF = {"text": "Невский пр., д. 28", "lat": 59.9355, "lon": 30.3257}
PARCEL = {"weight_kg": 2.5}
RECIPIENT = {"name": "Анна Петрова", "phone": "+79112345678"}


def _register(client, name, email, phone, role):
    r = client.post("/v1/auth/register", json={
        "name": name, "email": email, "phone": phone,
        "password": "SuperPassword123", "role": role,
    })
    assert r.status_code == 201, r.text
    return r.json()


def _seed_order(courier_profile_id, client_user_id, status):
    """Заказ через ORM-сессию напрямую (создание через API — заглушка)."""
    from app.db.session import AsyncSessionLocal
    from app.db import models
    from common.enums import OrderStatus

    async def run():
        async with AsyncSessionLocal() as s:
            order = models.Order(
                client_id=client_user_id,
                courier_id=courier_profile_id,
                status=OrderStatus(status),
                pickup=PICKUP, dropoff=DROPOFF,
                parcel=PARCEL, recipient=RECIPIENT,
            )
            s.add(order)
            await s.commit()
            await s.refresh(order)
            return order.id

    import asyncio
    return asyncio.get_event_loop().run_until_complete(run()) \
        if False else asyncio.run(run())


def _seed_courier_profile(user_id):
    """Одобренный рабочий курьер: профиль уже создан регистрацией —
    обновить его (free) и включить пользователя, как approve у админа."""
    from sqlalchemy import select

    from app.db.session import AsyncSessionLocal
    from app.db import models
    from common.enums import ShiftStatus

    async def run():
        async with AsyncSessionLocal() as s:
            user = await s.get(models.User, user_id)
            assert user is not None
            profile = (
                await s.execute(
                    select(models.Courier).where(models.Courier.user_id == user_id)
                )
            ).scalar_one_or_none()
            if profile is None:
                profile = models.Courier(user_id=user_id)
                s.add(profile)
            profile.shift_status = ShiftStatus.FREE
            user.status = "active"
            await s.commit()
            await s.refresh(profile)
            return profile.id

    import asyncio
    return asyncio.run(run())


@pytest.fixture()
def seeded(client):
    """Сид-данные (регистрации + профили + заказы) для ОДНОГО теста.

    client из conftest уже очистил таблицы; после теста данные исчезнут
    вместе с его фикстурой, поэтому каждый тест получает свежий набор.
    """
    ivan = _register(client, "Иван", "ivan@example.com", "+79111234567", "courier")
    petr = _register(client, "Пётр", "petr@example.com", "+79119876543", "courier")
    maria = _register(client, "Мария", "maria@example.com", "+79117770001", "client")
    admin = _register(client, "Админ", "admin@example.com", "+79117770002", "admin")

    # JWT несёт id пользователя; профиль core.couriers создаём SQL-ом.
    import jwt as pyjwt
    from app.config import JWT_SECRET

    def uid(tok):
        return int(pyjwt.decode(tok, JWT_SECRET, algorithms=["HS256"])["sub"])

    ivan_uid = uid(ivan["access_token"])
    petr_uid = uid(petr["access_token"])
    maria_uid = uid(maria["access_token"])

    # После правки регистрации профиль core.couriers создаётся сразу с
    # пользователем ('pending'); _seed_courier_profile включает обоих.
    # Пётр перелогинивается — исходный сценарий claim-теста сохранён.
    ivan_profile = _seed_courier_profile(ivan_uid)
    petr_profile = _seed_courier_profile(petr_uid)
    petr2 = client.post("/v1/auth/login", json={
        "email": "petr@example.com", "password": "SuperPassword123"}).json()

    o1 = _seed_order(ivan_profile, maria_uid, "assigned")
    o2 = _seed_order(petr_profile, maria_uid, "in_transit")
    o3 = _seed_order(None, maria_uid, "created")
    o4 = _seed_order(ivan_profile, maria_uid, "delivered")

    return {
        "ivan": ivan, "petr": petr2, "maria": maria, "admin": admin,
        "o1": o1, "o2": o2, "o3": o3, "o4": o4,
        "ivan_profile": ivan_profile, "petr_profile": petr_profile,
    }


def _bearer(tok):
    return {"Authorization": f"Bearer {tok}"}


class TestCommonOrdersEndpoint:
    """GET /v1/orders/{order_id} — участники (клиент/курьер/админ)."""

    def test_assigned_courier_reads_card(self, client, seeded):
        r = client.get(f"/v1/orders/{seeded['o1']}",
                       headers=_bearer(seeded["ivan"]["access_token"]))
        assert r.status_code == 200
        body = r.json()
        assert body["recipient"]["name"] == "Анна Петрова"
        assert body["dropoff"]["text"] == "Невский пр., д. 28"

    def test_client_owner_reads_card(self, client, seeded):
        r = client.get(f"/v1/orders/{seeded['o1']}",
                       headers=_bearer(seeded["maria"]["access_token"]))
        assert r.status_code == 200

    def test_admin_reads_any_card(self, client, seeded):
        r = client.get(f"/v1/orders/{seeded['o1']}",
                       headers=_bearer(seeded["admin"]["access_token"]))
        assert r.status_code == 200

    def test_foreign_courier_404(self, client, seeded):
        r = client.get(f"/v1/orders/{seeded['o1']}",
                       headers=_bearer(seeded["petr"]["access_token"]))
        assert r.status_code == 404

    def test_missing_order_404(self, client, seeded):
        r = client.get("/v1/orders/99999",
                       headers=_bearer(seeded["ivan"]["access_token"]))
        assert r.status_code == 404

    def test_no_token_401(self, client, seeded):
        r = client.get(f"/v1/orders/{seeded['o1']}")
        assert r.status_code == 401

    def test_courier_not_participant_404(self, client, seeded):
        # Олег — свежая заявка ('pending', профиль создан регистрацией):
        # чужой заказ для него «не существует» (404 — существование чужих
        # заказов не раскрываем). До правки регистрации курьер без профиля
        # получал здесь 403; легаси-токен без профиля его получит и сейчас.
        oleg = _register(client, "Олег", "oleg@example.com", "+79117770003", "courier")
        r = client.get(f"/v1/orders/{seeded['o1']}",
                       headers=_bearer(oleg["access_token"]))
        assert r.status_code == 404


class TestCourierClaim:
    """courier_id claim из JWT (ревью: STUB_COURIER_ID → TokenData.courier_id)."""

    def test_petr_token_contains_claim(self, seeded):
        import jwt as pyjwt
        from app.config import JWT_SECRET

        payload = pyjwt.decode(seeded["petr"]["access_token"], JWT_SECRET,
                               algorithms=["HS256"])
        assert payload["courier_id"] == seeded["petr_profile"]

    def test_legacy_token_without_claim_db_fallback(self, client, seeded):
        """Старый формат токена (без courier_id claim — выпущен до правки
        регистрации, когда профиль не создавался): профиль резолвится из
        БД по couriers.user_id — DB-fallback из ревью сохраняется."""
        import jwt as pyjwt

        from app.config import ACCESS_TTL_MINUTES, JWT_SECRET
        from common.security import create_access_token

        ivan_uid = int(pyjwt.decode(seeded["ivan"]["access_token"], JWT_SECRET,
                                    algorithms=["HS256"])["sub"])
        legacy = create_access_token(ivan_uid, "courier", JWT_SECRET,
                                     ttl_minutes=ACCESS_TTL_MINUTES)
        assert "courier_id" not in pyjwt.decode(legacy, JWT_SECRET,
                                                algorithms=["HS256"])

        r = client.get(f"/v1/couriers/orders/{seeded['o1']}",
                       headers=_bearer(legacy))
        assert r.status_code == 200

    def test_courier_with_claim_reads_own_order(self, client, seeded):
        r = client.get(f"/v1/couriers/orders/{seeded['o2']}",
                       headers=_bearer(seeded["petr"]["access_token"]))
        assert r.status_code == 200
        assert r.json()["status"] == "in_transit"

    def test_courier_with_claim_cannot_read_foreign(self, client, seeded):
        r = client.get(f"/v1/couriers/orders/{seeded['o1']}",
                       headers=_bearer(seeded["petr"]["access_token"]))
        assert r.status_code == 404


class TestCourierOrdersEndpoint:
    """GET /v1/couriers/orders + /{order_id} — реальные данные."""

    def test_list_returns_only_active_own(self, client, seeded):
        r = client.get("/v1/couriers/orders",
                       headers=_bearer(seeded["ivan"]["access_token"]))
        assert r.status_code == 200
        body = r.json()
        ids = [it["id"] for it in body["items"]]
        assert ids == [seeded["o1"]]  # o4 delivered скрыт, o2/o3 чужие

    def test_card_shape(self, client, seeded):
        r = client.get(f"/v1/couriers/orders/{seeded['o1']}",
                       headers=_bearer(seeded["ivan"]["access_token"]))
        assert r.status_code == 200
        body = r.json()
        assert body["recipient_name"] == "Анна Петрова"
        assert body["pickup_text"] == "Лиговский пр., д. 50"
        assert body["pickup_lat"] == 59.92 and body["pickup_lon"] == 30.36
        assert body["lat"] == 59.9355 and body["lon"] == 30.3257

    def test_delivered_card_still_readable(self, client, seeded):
        r = client.get(f"/v1/couriers/orders/{seeded['o4']}",
                       headers=_bearer(seeded["ivan"]["access_token"]))
        assert r.status_code == 200

    def test_client_on_courier_route_403(self, client, seeded):
        r = client.get(f"/v1/couriers/orders/{seeded['o1']}",
                       headers=_bearer(seeded["maria"]["access_token"]))
        assert r.status_code == 403

    def test_no_token_401(self, client, seeded):
        r = client.get("/v1/couriers/orders")
        assert r.status_code == 401

    def test_courier_without_profile_403(self, client, seeded):
        """Репорт Паши: неотклонённая заявка ('pending') на курьерские роуты
        не попадает — 403 с причиной, отличной от «профиль не найден»."""
        oleg = _register(client, "Олег", "oleg2@example.com", "+79117770004", "courier")
        r = client.get("/v1/couriers/orders",
                       headers=_bearer(oleg["access_token"]))
        assert r.status_code == 403
        assert "not approved" in r.json()["detail"]
