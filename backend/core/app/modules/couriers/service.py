"""Слой логики: правила предметной области. Данные берёт только через repository.py.

Карточка и список заказов курьера. Правило одно: курьер видит только заказы,
назначенные его профилю (orders.courier_id == core.couriers.id).

Идентификация профиля (ревью: STUB_COURIER_ID → courier_id из JWT):
api-слой передаёт сюда courier_id из claim-а токена; если claim-а нет
(старый токен), профиль достаётся из БД по couriers.user_id (DB-fallback).
Профиль не найден — AccessDeniedError (403, «не прошёл онбординг»).

Смены (POST /v1/couriers/shift/start|end) — реальные: shift_status меняется
в БД той же транзакцией, что и событие courier.shift_changed в outbox (контракт
common/event_models.CourierShiftChanged). Повторный вызов без изменения статуса
ничего не пишет (идемпотентность: нет события — нет спама в очередях).

Кандидаты автоназначения (GET /internal/couriers/available): на смене
(shift_status != off) И с незанятым лимитом (active_orders <
max_active_orders; active_orders — заказы в assigned/picked_up/in_transit)
И с пользователем в статусе «Активна» (заблокированного админом курьера
автоназначение не видит, пока его не разблокируют). Счёт заказов берётся
у модуля orders (OrderRepository) — как и в OrderService, сервис может
работать с несколькими репозиториями своей схемы.

Пересчёт free/busy по лимиту (задача 9 плана): после каждой мутации заказа
у курьера (assign/release/статусы/отмена) модуль orders вызывает
recalc_shift_status — смена считается из числа активных заказов, а событие
courier.shift_changed публикуется только при реальном изменении. off —
«запертый» статус: пересчёт его не трогает (см. shift_rules.py).
"""
from __future__ import annotations

from common.enums import ShiftStatus
from common.event_models import CourierShiftChanged, EventEnvelope
from common.outbox import write_event

from app.db.models import Courier, Order, OutboxEvent
from app.modules.couriers.repository import CourierRepository
from app.modules.couriers.schemas import AvailableCourierResponse
from app.modules.orders.repository import OrderRepository
from app.modules.orders.service import AccessDeniedError, OrderNotFoundError


class ShiftConflictError(Exception):
    """Смену нельзя закрыть с активными заказами (→ 409).

    Тело — контракт 409-х ядра {code, current_status, reason} плюс счётчик
    active_orders (сколько заказов мешают закрыть смену; приложение
    показывает его на экране смены).
    """

    def __init__(self, shift_status: ShiftStatus, active_orders: int) -> None:
        super().__init__(
            f"Courier has {active_orders} active orders; deliver, refuse or "
            f"reassign them before ending the shift"
        )
        self.code = "active_orders_exist"
        self.current_status = shift_status
        self.active_orders = active_orders


class CourierService:
    """Заказы, назначенные курьеру, с проверкой профиля; смены и кандидаты."""

    def __init__(self, session) -> None:
        self.session = session
        self.couriers = CourierRepository(session)
        self.orders = OrderRepository(session)

    async def get_profile_id_by_user_id(self, user_id: int) -> int | None:
        """users.id → core.couriers.id. None — профиля нет (DB-fallback)."""
        return await self.couriers.get_profile_id_by_user_id(user_id)

    async def get_user_status(self, user_id: int) -> str | None:
        """users.status для guard-а курьерских роутов (см. api.get_current_courier).

        Проверка прав делается по БД, а не по JWT: после approve админом
        курьеру не нужно перелогиниваться (старый токен «не знает» про
        одобрение, но users.status уже 'active').
        """
        return await self.couriers.get_user_status(user_id)

    async def get_assigned_order(self, order_id: int, courier_id: int) -> Order:
        """Карточка заказа, назначенного курьеру. Чужой/несуществующий → 404.

        courier_id — id профиля core.couriers (из claim-а JWT или DB-fallback).
        """
        order = await self.orders.get_by_id(order_id)
        if order is None or order.courier_id != courier_id:
            raise OrderNotFoundError
        return order

    async def list_assigned_orders(self, courier_id: int, limit: int = 50) -> list:
        """Активные заказы курьера (assigned / picked_up / in_transit), новые сверху."""
        return await self.orders.list_by_courier(courier_id, limit=limit)

    # ------------------------------------------------------------------
    # Смены: shift_status в БД + courier.shift_changed одной транзакцией
    # ------------------------------------------------------------------

    async def _set_shift(
        self, courier_id: int, target: ShiftStatus, *, forbid_active_orders: bool = False
    ) -> Courier:
        """Смена статуса под блокировкой профиля (SELECT ... FOR UPDATE).

        Статус не изменился — ничего не пишем и не публикуем (идемпотентно).
        Изменился — UPDATE и courier.shift_changed уходят одним коммитом:
        событие не может уехать без изменения (и наоборот).

        forbid_active_orders=True (для shift/end, репорт Паши + ревью):
        переход в off запрещён, пока у курьера есть активные заказы —
        409 ShiftConflictError. Счёт заказов идёт под блокировкой профиля
        (назначение /internal/orders/{id}/assign берёт тот же лок в первую
        очередь — гонка «назначили между проверкой и закрытием» исключена).
        """
        profile = await self.couriers.get_profile_by_id_for_update(courier_id)
        if profile is None:
            # JWT с ролью courier есть, а профиля в core.couriers нет.
            raise AccessDeniedError("Courier profile not found")

        if profile.shift_status != target:
            if forbid_active_orders:
                active_orders = await self.orders.count_active_by_courier(courier_id)
                if active_orders > 0:
                    raise ShiftConflictError(profile.shift_status, active_orders)

            profile.shift_status = target
            write_event(
                self.session,
                OutboxEvent,
                EventEnvelope.wrap(
                    CourierShiftChanged(
                        courier_id=profile.id,
                        shift_status=target,
                        reason=None,
                    ),
                    "core",
                ),
            )
            await self.session.flush()
            await self.session.refresh(profile)
            await self.session.commit()
        return profile

    async def start_shift(self, courier_id: int) -> Courier:
        """shift/start: курьер на смене и свободен (free).

        free — «на смене, можно назначать»: после этого курьер появляется
        в /internal/couriers/available (пока не заполнит лимит). Если курьер
        уже «Занят» (лимит полон после прошлого назначения), start переводит
        его в free, а следующая мутация заказа пересчитает обратно в busy —
        блокировать выход на смену из-за полного лимита незачем.
        """
        return await self._set_shift(courier_id, ShiftStatus.FREE)

    async def end_shift(self, courier_id: int) -> Courier:
        """shift/end: курьер вне смены (off) — автоназначение его не видит.

        Решение по репорту Паши (ревью просило 409): закрыть смену с
        активными заказами (assigned/picked_up/in_transit) нельзя —
        ShiftConflictError → 409 active_orders_exist, смена остаётся
        free/busy, событие не публикуется. Сначала курьер довозит заказы
        (или отказывается до забора, либо администратор переназначает),
        затем закрывает смену. Кнопку в приложении при активных заказах
        блокируют и так — контракт держит инвариант для любого клиента.
        Повторный вызов в статусе off — 200 без изменений и без события
        (идемпотентность).
        """
        return await self._set_shift(
            courier_id, ShiftStatus.OFF, forbid_active_orders=True
        )

    async def get_shift(self, courier_id: int) -> tuple[Courier, int]:
        """Текущая смена + счёт активных заказов (GET /v1/couriers/shift).

        Счётчик нужен мобильному экрану смены (задача 6 плана у Паши):
        «Свободен/Занят/Не на смене + счётчик заказов из ответа».
        Профиль не найден — AccessDeniedError (403).
        """
        profile = await self.couriers.get_profile_by_id(courier_id)
        if profile is None:
            raise AccessDeniedError("Courier profile not found")
        active_orders = await self.orders.count_active_by_courier(courier_id)
        return profile, active_orders

    # ------------------------------------------------------------------
    # /internal/couriers/available: кандидаты автоназначения
    # ------------------------------------------------------------------

    async def available_couriers(
        self,
        positions=None,
    ) -> list[AvailableCourierResponse]:
        """GET /internal/couriers/available (dispatch, каждый обход очереди).

        Условия контракта: courier_id — core.couriers.id; только на смене
        (shift_status != off) и со свободным лимитом (active_orders <
        max_active_orders) и с пользователем «Активна» (заблокированный
        курьер не кандидат). active_orders — заказы курьера в статусах
        assigned / picked_up / in_transit (доставленные и отменённые лимит
        не занимают). Пустой список — штатно (нет курьеров на смене).

        positions — клиент tracking (positions.py) для фильтра «свежие
        координаты» из задачи 10: курьеры без свежего положения получают
        degraded=true и остаются в списке (dispatch сам решает, что с ними
        делать — SelectCourier их отфильтрует; недоступность tracking не
        должна превращать ручку в 500). None — координаты не запрашиваются
        (сервисное использование без tracking), поле degraded не теряет
        смысла: оно означает «нет свежего положения», а не «tracking упал».
        """
        profiles = await self.couriers.list_on_shift_active()
        counts = await self.orders.active_counts_by_courier()
        return [
            AvailableCourierResponse(
                courier_id=p.id,
                shift_status=p.shift_status,
                active_orders=counts.get(p.id, 0),
                max_active_orders=p.max_active_orders,
                degraded=positions is not None
                and not await positions.has_position(p.id),
            )
            for p in profiles
            if counts.get(p.id, 0) < p.max_active_orders
        ]

