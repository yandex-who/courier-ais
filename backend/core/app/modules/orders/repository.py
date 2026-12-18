"""Слой данных: доступ к схеме БД `core` (и только к ней).

Чтение и запись заказов. Транзакциями владеет service-слой (транзакционный
outbox: заказ + история + событие в ОДНОЙ транзакции), поэтому методы
репозитория только выполняют запросы/добавляют объекты в сессию и НЕ
коммитят — кроме явно безtransactionных читающих методов.

Блокировка строки для /internal/orders/{id}/assign — SELECT ... FOR UPDATE:
два параллельных назначения sees one и second gets 409 (НЭ7). На SQLite
(интеграционные тесты) диалект молча игнорирует FOR UPDATE — блокировки
обеспечивает Postgres, тесты проверяют сам конфликт по статусу.
"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from common.enums import OrderStatus
from app.db.models import Order

# Статусы, в которых заказ числится «рабочим» для курьера.
ACTIVE_COURIER_STATUSES = (
    OrderStatus.ASSIGNED,
    OrderStatus.PICKED_UP,
    OrderStatus.IN_TRANSIT,
)

# Активные заказы клиента: ещё в работе, не доставлен и не отменён.
ACTIVE_CLIENT_STATUSES = (
    OrderStatus.CREATED,
    OrderStatus.ASSIGNED,
    OrderStatus.PICKED_UP,
    OrderStatus.IN_TRANSIT,
)

# История клиента: завершённые заказы.
HISTORY_CLIENT_STATUSES = (
    OrderStatus.DELIVERED,
    OrderStatus.CANCELLED,
)

# Заказ ещё можно менять клиенту/админу — до «Забран» (план работ, M3).
EDITABLE_STATUSES = (
    OrderStatus.CREATED,
    OrderStatus.ASSIGNED,
)


class OrderRepository:
    """Чтение и запись core.orders."""

    def __init__(self, session: AsyncSession):
        self.session = session

    # ------------------------------------------------------------------
    # Точечные чтения
    # ------------------------------------------------------------------

    async def get_by_id(self, order_id: int) -> Order | None:
        """Заказ по PK или None."""
        return await self.session.get(Order, order_id)

    async def get_by_id_for_update(self, order_id: int) -> Order | None:
        """Заказ по PK с блокировкой строки (SELECT ... FOR UPDATE).

        Для assign: вторая параллельная транзакция ждёт окончания первой
        и видит уже обновлённый статус → отдаёт 409, а не перезаписывает.
        """
        res = await self.session.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        return res.scalar_one_or_none()

    # ------------------------------------------------------------------
    # Списки
    # ------------------------------------------------------------------

    async def list_by_client(
        self,
        client_id: int,
        *,
        statuses: list[OrderStatus] | None = None,
        status: OrderStatus | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Order], int]:
        """Заказы клиента: свои и только свои (права — в service-слое).

        statuses — набор статусов скоупа (активные/история/все);
        status — точечный фильтр ?status= поверх него.
        Возвращает (порядок страниц, всего строк).
        """
        stmt = select(Order).where(Order.client_id == client_id)
        count_stmt = select(func.count()).select_from(Order).where(
            Order.client_id == client_id
        )
        if statuses is not None:
            stmt = stmt.where(Order.status.in_(statuses))
            count_stmt = count_stmt.where(Order.status.in_(statuses))
        if status is not None:
            stmt = stmt.where(Order.status == status)
            count_stmt = count_stmt.where(Order.status == status)
        total = (await self.session.execute(count_stmt)).scalar_one()
        rows = await self.session.execute(
            stmt.order_by(Order.created_at.desc(), Order.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(rows.scalars().all()), total

    async def list_all(
        self,
        *,
        statuses: list[OrderStatus] | None = None,
        status: OrderStatus | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Order], int]:
        """Все заказы (админ). Фильтры и пагинация — как в list_by_client."""
        stmt = select(Order)
        count_stmt = select(func.count()).select_from(Order)
        if statuses is not None:
            stmt = stmt.where(Order.status.in_(statuses))
            count_stmt = count_stmt.where(Order.status.in_(statuses))
        if status is not None:
            stmt = stmt.where(Order.status == status)
            count_stmt = count_stmt.where(Order.status == status)
        total = (await self.session.execute(count_stmt)).scalar_one()
        rows = await self.session.execute(
            stmt.order_by(Order.created_at.desc(), Order.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(rows.scalars().all()), total

    async def list_by_courier(
        self, courier_id: int, limit: int = 50
    ) -> list[Order]:
        """Активные заказы курьера (assigned / picked_up / in_transit), новые сверху.

        courier_id — id профиля в core.couriers (FK orders.courier_id).
        Доставленные и отменённые в рабочий список курьера не попадают.
        """
        res = await self.session.execute(
            select(Order)
            .where(Order.courier_id == courier_id)
            .where(Order.status.in_(ACTIVE_COURIER_STATUSES))
            .order_by(Order.created_at.desc(), Order.id.desc())
            .limit(limit)
        )
        return list(res.scalars().all())

    async def list_pending(self, limit: int = 50) -> list[Order]:
        """Заказы, ждущие назначения (очередь dispatch, ФТ-25).

        Условия контракта /internal/orders/pending: статус `created`,
        не тестовый (НЭ8), автоназначение не отключено; старые первыми
        (FIFO) — «повторный обход по возрасту заказа» берёт голову списка.
        """
        res = await self.session.execute(
            select(Order)
            .where(Order.status == OrderStatus.CREATED)
            .where(Order.is_test.is_(False))
            .where(Order.auto_assign_disabled.is_(False))
            .order_by(Order.created_at.asc(), Order.id.asc())
            .limit(limit)
        )
        return list(res.scalars().all())

    async def count_active_by_courier(self, courier_id: int) -> int:
        """Сколько «рабочих» заказов у курьера (assigned/picked_up/in_transit).

        Тот же набор ACTIVE_COURIER_STATUSES, что и в списке курьера:
        доставленные и отменённые лимит не занимают. Используется в assign
        для проверки max_active_orders (защита от гонки с /available).
        """
        res = await self.session.execute(
            select(func.count())
            .select_from(Order)
            .where(Order.courier_id == courier_id)
            .where(Order.status.in_(ACTIVE_COURIER_STATUSES))
        )
        return int(res.scalar_one())

    async def active_counts_by_courier(self) -> dict[int, int]:
        """active_orders для ВСЕХ курьеров одним запросом (GROUP BY).

        Для GET /internal/couriers/available: ключ — core.couriers.id;
        курьеры без активных заказов в словарь не попадают (нет записей
        в GROUP BY) — сервис-слой читает их как 0.
        """
        res = await self.session.execute(
            select(Order.courier_id, func.count())
            .where(Order.courier_id.is_not(None))
            .where(Order.status.in_(ACTIVE_COURIER_STATUSES))
            .group_by(Order.courier_id)
        )
        return {int(cid): int(cnt) for cid, cnt in res.all()}

    # ------------------------------------------------------------------
    # Запись (транзакцию открывает и закрывает service-слой)
    # ------------------------------------------------------------------

    def add(self, order: Order) -> None:
        """Поставить заказ в сессию (INSERT при flush/commit)."""
        self.session.add(order)

    def add_history(self, history) -> None:
        """Поставить запись журнала в сессию."""
        self.session.add(history)
