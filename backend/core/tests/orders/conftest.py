"""Общие хелперы тестов модуля orders (файлы test_orders_*).

Регистрация пользователей — через живой API identity (токены настоящие),
профили курьеров и заказы с произвольными статусами — прямо в ORM,
как в test_orders_cards.py: создание заказов через API тестируется отдельно.
"""
from __future__ import annotations

import asyncio

from sqlalchemy import select

PICKUP = {"text": "Лиговский пр., д. 50", "lat": 59.92, "lon": 30.36}
DROPOFF = {"text": "Невский пр., д. 28", "lat": 59.9355, "lon": 30.3257}
PARCEL = {"weight_kg": 2.5, "size": "M"}
RECIPIENT = {"name": "Анна Петрова", "phone": "+79112345678"}


def register(client, name, email, phone, role):
    r = client.post("/v1/auth/register", json={
        "name": name, "email": email, "phone": phone,
        "password": "SuperPassword123", "role": role,
    })
    assert r.status_code == 201, r.text
    return r.json()


def bearer(tok):
    return {"Authorization": f"Bearer {tok}"}


def user_id_of(tok):
    import jwt as pyjwt
    from app.config import JWT_SECRET
    return int(pyjwt.decode(tok, JWT_SECRET, algorithms=["HS256"])["sub"])


def seed_courier_profile(user_id, shift="free", max_active=10):
    """Одобренный рабочий курьер.

    После правки регистрации (репорт Паши) профиль создаётся при
    регистрации, а пользователь — 'pending': обновляем уже существующий
    профиль (смена/лимит) и включаем пользователя, как это делает админский
    approve. Для легаси-пользователя без профиля — создаём (прежний путь).
    """
    from sqlalchemy import select

    from app.db.session import AsyncSessionLocal
    from app.db import models
    from common.enums import ShiftStatus

    async def run():
        async with AsyncSessionLocal() as s:
            user = await s.get(models.User, user_id)
            assert user is not None, "seed_courier_profile: user not found"
            profile = (
                await s.execute(
                    select(models.Courier).where(models.Courier.user_id == user_id)
                )
            ).scalar_one_or_none()
            if profile is None:
                profile = models.Courier(user_id=user_id)
                s.add(profile)
            profile.shift_status = ShiftStatus(shift)
            profile.max_active_orders = max_active
            user.status = "active"
            await s.commit()
            await s.refresh(profile)
            return profile.id

    return asyncio.run(run())


def drop_courier_profile(user_id):
    """Удалить профиль курьера — моделирует легаси-пользователя без
    профиля (создан до правки регистрации) или отклонённую заявку.
    Возвращает прежний id профиля (None — профиля и не было)."""
    from sqlalchemy import delete, select

    from app.db.session import AsyncSessionLocal
    from app.db import models

    async def run():
        async with AsyncSessionLocal() as s:
            pid = (
                await s.execute(
                    select(models.Courier.id).where(models.Courier.user_id == user_id)
                )
            ).scalar_one_or_none()
            if pid is not None:
                await s.execute(
                    delete(models.Courier).where(models.Courier.user_id == user_id)
                )
                await s.commit()
            return pid

    return asyncio.run(run())


def seed_order(
    *,
    client_id,
    courier_id=None,
    partner_id=None,
    external_id=None,
    status="created",
    is_test=False,
    auto_assign_disabled=False,
    pickup=PICKUP,
    dropoff=DROPOFF,
    parcel=PARCEL,
    recipient=RECIPIENT,
    comment=None,
):
    """Заказ напрямую через ORM (для статусов, недостижимых через API)."""
    from app.db.session import AsyncSessionLocal
    from app.db import models
    from common.enums import OrderStatus

    async def run():
        async with AsyncSessionLocal() as s:
            order = models.Order(
                client_id=client_id,
                courier_id=courier_id,
                partner_id=partner_id,
                external_id=external_id,
                status=OrderStatus(status),
                is_test=is_test,
                auto_assign_disabled=auto_assign_disabled,
                pickup=pickup,
                dropoff=dropoff,
                parcel=parcel,
                recipient=recipient,
                comment=comment,
            )
            s.add(order)
            await s.commit()
            await s.refresh(order)
            return order.id

    return asyncio.run(run())


def db_snapshot():
    """(orders, history, outbox) — снимок таблиц для ассертов."""
    from app.db.session import AsyncSessionLocal
    from app.db import models

    async def run():
        async with AsyncSessionLocal() as s:
            orders = (await s.execute(
                select(models.Order).order_by(models.Order.id)
            )).scalars().all()
            history = (await s.execute(
                select(models.StatusHistory).order_by(models.StatusHistory.id)
            )).scalars().all()
            outbox = (await s.execute(
                select(models.OutboxEvent).order_by(models.OutboxEvent.id)
            )).scalars().all()
            return orders, history, outbox

    return asyncio.run(run())
