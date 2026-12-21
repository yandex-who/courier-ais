"""
Слой данных: доступ к схеме БД `core` (и только к ней).

Реальные запросы для маппинга «JWT users.id → профиль core.couriers.id»
(orders.courier_id ссылается на профили, а в токене курьера лежит users.id)
и для очереди кандидатов автоназначения (GET /internal/couriers/available).
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from common.enums import ShiftStatus
from app.db.models import Courier


class CourierRepository:
    """Чтение профилей курьеров из core.couriers."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_profile_by_user_id(self, user_id: int) -> Courier | None:
        """Профиль курьера по users.id (sub из JWT). 1:1 через uq_couriers_user_id."""
        res = await self.session.execute(
            select(Courier).where(Courier.user_id == user_id)
        )
        return res.scalar_one_or_none()

    async def get_profile_id_by_user_id(self, user_id: int) -> int | None:
        """Только id профиля по users.id — для DB-fallback, когда в JWT нет
        courier_id claim-а (старые токены). None — профиля нет."""
        res = await self.session.execute(
            select(Courier.id).where(Courier.user_id == user_id)
        )
        return res.scalar_one_or_none()

    async def get_profile_by_id(self, courier_id: int) -> Courier | None:
        """Профиль по couriers.id — обратный маппинг для событий (notify):
        courier_user_id в OrderSnapshot и previous_courier_user_id в
        order.released берутся из couriers.user_id, а не из couriers.id."""
        return await self.session.get(Courier, courier_id)

    async def get_profile_by_id_for_update(self, courier_id: int) -> Courier | None:
        """Профиль по couriers.id с блокировкой строки (SELECT ... FOR UPDATE).

        Для assign: проверка смены/лимита под блокировкой — защита от гонки
        «между /available и /assign курьер ушёл со смены / набрал лимит».
        Для смен (shift/start|end) и пересчёта после мутации заказа
        (orders/partners._recalc_courier_shift): изменение shift_status и
        счётчик активных заказов сериализуются на строке профиля. На SQLite
        (тесты) FOR UPDATE молча игнорируется — целостность до последней
        инстанции держит Postgres.
        """
        res = await self.session.execute(
            select(Courier).where(Courier.id == courier_id).with_for_update()
        )
        return res.scalar_one_or_none()

    async def get_user_status(self, user_id: int) -> str | None:
        """users.status для guard-а курьерских роутов.

        'active' — одобренный курьер; 'pending' — заявка ждёт модерации
        (план М1: «на курьерские роуты не попадает»); 'blocked'/'rejected'
        — доступ закрыт админом. None — пользователя нет.
        """
        from app.db.models import User

        res = await self.session.execute(
            select(User.status).where(User.id == user_id)
        )
        return res.scalar_one_or_none()

    async def list_on_shift(self) -> list[Courier]:
        """Профили курьеров-кандидатов автоназначения (free/busy), по id.

        На смене и «в строю»: free и busy («busy» тоже кандидат — фильтр
        по лимиту активных заказов накладывает сервис-слой, данные об
        orders — у модуля orders). off и ending исключаются сразу:
        оба статуса не получают новых заказов (ending — «заканчивает
        смену», довозит активные заказы; прежний фильтр «не off» после
        введения ending пропускал бы его в кандидаты — репорт Макара).
        """
        res = await self.session.execute(
            select(Courier)
            .where(Courier.shift_status.in_((ShiftStatus.FREE, ShiftStatus.BUSY)))
            .order_by(Courier.id)
        )
        return list(res.scalars().all())

    async def list_on_shift_active(self) -> list[Courier]:
        """Кандидаты автоназначения: free/busy И пользователь «Активна» (задача 10).

        JOIN core.users: заблокированный админом курьер (users.status != 'active')
        не кандидат в автоназначение, пока его не разблокируют — блокировка
        и так не снимает назначенные заказы, но НОВЫЕ назначать нельзя.
        users.status — строка ('active' / 'blocked' / ...), см. модель User:
        отдельного enum в common.enums нет, значение из словаря identity.
        """
        from app.db.models import User

        res = await self.session.execute(
            select(Courier)
            .join(User, Courier.user_id == User.id)
            .where(Courier.shift_status.in_((ShiftStatus.FREE, ShiftStatus.BUSY)))
            .where(User.status == "active")
            .order_by(Courier.id)
        )
        return list(res.scalars().all())
