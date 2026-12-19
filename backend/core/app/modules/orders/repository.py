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

from datetime import datetime, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from common.enums import OrderStatus
from app.db.models import Order, StatusHistory, User


def as_utc(dt: datetime) -> datetime:
    """Привести значение БД к aware-UTC.

    Postgres (timestamptz) отдаёт aware, а SQLite в тестах — naive (server_default
    CURRENT_TIMESTAMP без смещения). Приведение здесь, а не в запросах: строковые
    сравнения дат между naive/aware форматами в SQLite ненадёжны, а объёмы
    кандидатов «проблемных» — операционные, не отчётные.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt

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

    async def list_assigned_by_courier_for_update(self, courier_id: int) -> list[Order]:
        """Заказы курьера в статусе assigned, строки под блокировкой (FOR UPDATE).

        Для снятия всех назначенных заказов при блокировке пользователя
        (модуль admin): каждый заказ уходит в created + order.released, поэтому
        строки читаются под блокировкой — параллельный dispatch-assign по тому
        же заказу сериализуется, а не перезаписывает снятие.
        """
        res = await self.session.execute(
            select(Order)
            .where(Order.courier_id == courier_id)
            .where(Order.status == OrderStatus.ASSIGNED)
            .with_for_update()
            .order_by(Order.id)
        )
        return list(res.scalars().all())

    async def list_created_without_courier(self) -> list[Order]:
        """Кандидаты «Создан > N минут без курьера» (проблемные, задача 13).

        Временной порог накладывает сервис-слой в Python (as_utc): даты из БД
        в SQLite — naive, и сравнение в SQL между форматами ненадёжно.
        Не тестовые (НЭ8) — тестовые не назначаются и вечно висели бы в списке.
        """
        res = await self.session.execute(
            select(Order)
            .where(Order.status == OrderStatus.CREATED)
            .where(Order.courier_id.is_(None))
            .where(Order.is_test.is_(False))
            .order_by(Order.created_at.asc(), Order.id.asc())
        )
        return list(res.scalars().all())

    async def list_active_with_expected_at(self) -> list[Order]:
        """Незавершённые заказы с ожидаемым временем (кандидаты «просрочено»)."""
        res = await self.session.execute(
            select(Order)
            .where(Order.status.in_(ACTIVE_CLIENT_STATUSES))
            .where(Order.expected_at.is_not(None))
            .where(Order.is_test.is_(False))
            .order_by(Order.expected_at.asc(), Order.id.asc())
        )
        return list(res.scalars().all())

    async def list_in_delivery(self) -> list[Order]:
        """Заказы в работе с назначенным курьером (кандидаты «нет гео», задача 13).

        Только assigned/picked_up/in_transit и не тестовые (НЭ8): тот же
        критерий свежести координат, что у /internal/couriers/available.
        """
        res = await self.session.execute(
            select(Order)
            .where(Order.status.in_(ACTIVE_COURIER_STATUSES))
            .where(Order.courier_id.is_not(None))
            .where(Order.is_test.is_(False))
            .order_by(Order.created_at.asc(), Order.id.asc())
        )
        return list(res.scalars().all())

    async def delivered_durations(
        self,
        *,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
    ) -> list[tuple[int, float]]:
        """(order_id, минуты доставки) по доставленным не-тестовым заказам.

        Время доставки — из журнала: момент перехода в «Доставлен»
        (status_history.created_at) минус created_at заказа. Границы — по
        created_at ([from, to)); без границ — все доставленные (дашборд,
        модуль admin). Доставленный заказ без записи журнала (сид-данные)
        в выборку не попадает: время неизвестно, а updated_at трогают
        PATCH и события — догадываться по нему нельзя.

        Используется дашбордом admin (все доставленные) и отчётом reports
        (за период): оба читают заказы одним репозиторием orders.
        """
        stmt = (
            select(Order.id, StatusHistory.created_at, Order.created_at)
            .join(
                StatusHistory,
                and_(
                    StatusHistory.order_id == Order.id,
                    StatusHistory.to_status == OrderStatus.DELIVERED,
                ),
            )
            .where(Order.status == OrderStatus.DELIVERED)
            .where(Order.is_test.is_(False))
        )
        if created_from is not None:
            stmt = stmt.where(Order.created_at >= created_from)
        if created_to is not None:
            stmt = stmt.where(Order.created_at < created_to)
        res = await self.session.execute(stmt)
        durations: list[tuple[int, float]] = []
        for order_id, delivered_at, created_at in res.all():
            minutes = (as_utc(delivered_at) - as_utc(created_at)).total_seconds() / 60
            durations.append((order_id, round(minutes, 1)))
        return durations

    async def search(
        self,
        q: str | None = None,
        *,
        status: OrderStatus | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Order], int]:
        """Поиск заказов для админ-таблицы (задача 13): номер/телефон/адрес.

        q трактуется как (регистр не важен):
        - точный номер заказа — если q целое число;
        - подстрока в телефоне получателя (recipient->>'phone'), телефоне
          клиента (users.phone), адресах забора и доставки
          (pickup/dropoff->>'text').
        q не передан — список всех заказов; status уточняет фильтр.

        Тестовые заказы НЕ исключаются: поиск — операционный инструмент
        (в отличие от отчётов, НЭ8) — администратор должен находить и
        тестовые заказы тоже.
        """
        stmt = select(Order)
        count_stmt = select(func.count()).select_from(Order)
        if status is not None:
            stmt = stmt.where(Order.status == status)
            count_stmt = count_stmt.where(Order.status == status)
        if q:
            needle = q.strip()
            like = f"%{needle}%"
            cond = or_(
                Order.recipient["phone"].as_string().ilike(like),
                Order.pickup["text"].as_string().ilike(like),
                Order.dropoff["text"].as_string().ilike(like),
                User.phone.ilike(like),
            )
            if needle.isdigit():
                cond = or_(cond, Order.id == int(needle))
            # LEFT JOIN users: заказ партнёра без клиента не должен исчезать
            # из выдачи по фильтру, который его не касается.
            stmt = stmt.outerjoin(User, Order.client_id == User.id).where(cond)
            count_stmt = count_stmt.outerjoin(User, Order.client_id == User.id).where(cond)
        total = (await self.session.execute(count_stmt)).scalar_one()
        rows = await self.session.execute(
            stmt.order_by(Order.created_at.desc(), Order.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(rows.scalars().all()), total

    async def list_history(self, order_id: int) -> list[StatusHistory]:
        """Журнал переходов статуса заказа (карточка админа, задача 13).

        Порядок — по времени возникновения, затем по id: две записи одной
        секунды (переназначение) не меняют местами снятие и назначение.
        """
        res = await self.session.execute(
            select(StatusHistory)
            .where(StatusHistory.order_id == order_id)
            .order_by(StatusHistory.created_at.asc(), StatusHistory.id.asc())
        )
        return list(res.scalars().all())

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
