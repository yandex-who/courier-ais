"""Общие хелперы тестов модуля admin.

Регистрация — через живой API identity (токены настоящие), профили курьеров,
заказы, партнёры и журнал — прямо в ORM (как tests/orders/conftest.py).
tracking для «проблемных» подменяется заглушкой FakePositions (без сети):
список fresh — у кого есть свежая точка, остальных has_position=False.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

PICKUP = {"text": "Лиговский пр., д. 50", "lat": 59.92, "lon": 30.36}
DROPOFF = {"text": "Невский пр., д. 28", "lat": 59.9355, "lon": 30.3257}
PARCEL = {"weight_kg": 2.5, "size": "M"}
RECIPIENT = {"name": "Анна Петрова", "phone": "+79112345678"}


def register(client, name, email, phone, role):
    """Регистрация через API identity (201) → пара токенов."""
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
    client_id=None,
    courier_id=None,
    partner_id=None,
    external_id=None,
    status="created",
    is_test=False,
    auto_assign_disabled=False,
    expected_at=None,
    created_at=None,
    pickup=PICKUP,
    dropoff=DROPOFF,
    parcel=PARCEL,
    recipient=RECIPIENT,
    comment=None,
):
    """Заказ напрямую через ORM (статусы, недостижимые через API).

    created_at/expected_at переопределяются явно — для «проблемных»
    (просроченные создан/ожидаемое время) без ожидания в тесте.
    """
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
                expected_at=expected_at,
                pickup=pickup, dropoff=dropoff,
                parcel=parcel, recipient=recipient,
                comment=comment,
            )
            if created_at is not None:
                order.created_at = created_at
                order.updated_at = created_at
            s.add(order)
            await s.commit()
            await s.refresh(order)
            return order.id

    return asyncio.run(run())


def seed_partner(name="Магазин «Ромашка»", status="pending", api_key="pk_live_123456"):
    """Партнёр через ORM: заявка (pending), активный или заблокированный."""
    from app.db.session import AsyncSessionLocal
    from app.db import models

    async def run():
        async with AsyncSessionLocal() as s:
            partner = models.Partner(name=name, api_key=api_key, status=status)
            s.add(partner)
            await s.commit()
            await s.refresh(partner)
            return partner.id

    return asyncio.run(run())


def seed_history(
    order_id,
    to_status,
    *,
    from_status=None,
    initiator="system",
    initiator_id=None,
    reason=None,
    created_at=None,
):
    """Запись журнала статусов через ORM (для времени доставки/истории)."""
    from app.db.session import AsyncSessionLocal
    from app.db import models
    from common.enums import Initiator, OrderStatus

    async def run():
        async with AsyncSessionLocal() as s:
            row = models.StatusHistory(
                order_id=order_id,
                from_status=OrderStatus(from_status) if from_status else None,
                to_status=OrderStatus(to_status),
                initiator=Initiator(initiator),
                initiator_id=initiator_id,
                reason=reason,
            )
            if created_at is not None:
                row.created_at = created_at
            s.add(row)
            await s.commit()
            await s.refresh(row)
            return row.id

    return asyncio.run(run())


def db_snapshot():
    """(orders, history, outbox) — снимок таблиц для ассертов событий."""
    from sqlalchemy import select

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


def read_event(outbox_row):
    """Строка outbox → (event_type, payload) для ассертов событий."""
    from common.event_models import EventEnvelope

    envelope = EventEnvelope.model_validate(outbox_row.payload)
    return envelope.event_type, envelope.payload


class FakePositions:
    """Заглушка tracking-клиента: fresh — у кого есть свежая точка.

    Тот же контракт, что TrackingPositions.has_position (True/False, без
    исключений) — проверка «нет гео» идёт без сети.
    """

    def __init__(self, fresh: set[int] | None = None):
        self.fresh = set(fresh or set())

    async def has_position(self, courier_id: int) -> bool:
        return courier_id in self.fresh


@pytest.fixture()
def positions(client):
    """Подмена get_positions на FakePositions (пустая — «свежих точек нет»).

    Переопределение зависимости, а не сети: admin-эндпойнты берут клиент
    через Depends(get_positions) — как геокодер в тестах orders.
    """
    from app.modules.couriers.positions import get_positions

    fake = FakePositions()
    client.app.dependency_overrides[get_positions] = lambda: fake
    yield fake
    client.app.dependency_overrides.pop(get_positions, None)


@pytest.fixture()
def users(client):
    """Базовый набор: админ, клиент, курьер-заявка ('pending' после
    регистрации — профиль создаётся автоматически)."""
    admin = register(client, "Админ", "admin@example.com", "+79117770002", "admin")
    client_user = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    courier = register(client, "Олег", "oleg@example.com", "+79117770003", "courier")
    return {"admin": admin, "client": client_user, "courier": courier}


def hours_ago(n: float) -> datetime:
    """datetime n часов назад (UTC) — для expected_at/created_at в ORM-сиде."""
    return datetime.now(timezone.utc) - timedelta(hours=n)
