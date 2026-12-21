"""Слой логики модуля orders: правила предметной области.
Данные берёт только через repository.py.

Модуль orders — единственный, кто меняет заказ (см. README core):
создание, изменение, отмена, назначение (assign), снятие/отказ (release),
перевод статусов курьером. Любая мутация проходит статус-машину
(status_machine.py) и фиксируется ОДНОЙ транзакцией вместе с записью в журнал
status_history и событием в outbox (common.outbox.write_event): все операции
выполняются в одной сессии и коммитятся одним session.commit() — откат
(исключение до коммита, сессия закрывается в get_db_session без сохранения)
не оставляет полузаписей, а событие не уходит без изменения.

Правила доступа к карточке заказа («участники»):

| Роль      | Доступ                                            | Нет доступа |
|-----------|---------------------------------------------------|-------------|
| client    | заказ, где orders.client_id == его users.id       | 404         |
| courier   | заказ, где orders.courier_id == его профиль (core.couriers.id по users.id из JWT); любой статус — курьеру нужна карточка и в пути, и после доставки | 404 |
| admin     | все заказы (staff)                                | —           |

Семантика ошибок (не раскрываем существование чужих заказов):
- 401 — токен не передан / невалиден / истёк (проверка в api-слое);
- 403 — роль не допущена к эндпойнту вообще, либо у курьера нет профиля
  в core.couriers (неучтённый курьер);
- 404 — заказ не существует ИЛИ существует, но вызывающий не его участник;
- 409 — недопустимый переход статуса или изменение недоступного заказа.

Партнёры (role отсутствует в JWT — они ходят с api-key) читают свои заказы
через модуль partners, в эти эндпойнты не входят.

Initiator в журнале/событиях:
- клиент/курьер/админ — люди: initiator_id = их users.id из JWT;
- system — служебные переходы (assign от dispatch): initiator_id не
  заполняется;
- отказ курьера (release_order) — initiator=courier, initiator_id = users.id
  отказавшегося курьера для журнала status_history; notify по initiator != courier отличает отказ от
  снятия админом/системой и не шлёт курьеру уведомление о снятии с него самого.

Админские операции (M5, задачи 12–13 плана) — тоже здесь, потому что
инвариант «заказ меняет только модуль orders» (README core) не зависит
от того, кто нажал кнопку:
- reassign_order — ручное переназначение: снятие старого курьера
  (order.released, initiator=admin) + назначение новому (order.assigned,
  initiator=admin) + auto_assign_disabled=True (ФТ-44: после ручного выбора
  очередь автоназначения заказ не трогает) — ОДНОЙ транзакцией;
- release_courier_assigned_orders — снятие всех «Назначен» при блокировке
  курьера админом (commit=False: users.status и снятия пишет ОДНИМ
  коммитом модуль admin — «заблокирован + заказы возвращены в Создан»);
- отмена админом — уже существующий cancel_order (роль admin допущена
  на любом статусе, кроме «Доставлен»).

Пересчёт смены (задача 9 плана): каждая мутация, меняющая число активных
заказов курьера (assign / release / статусы / отмена), той же транзакцией
пересчитывает free↔busy по лимиту (shift_rules.resolve_shift_status) и при
реальном изменении публикует courier.shift_changed. Так статус «Занят» —
производная от счётчика, а не ручной флаг: dispatch-подписчик на
shift_changed обходит очередь и после освобождения курьера.
"""
from __future__ import annotations

from common.enums import Initiator, OrderStatus, Role, ShiftStatus
from common.event_models import (
    Address,
    CourierShiftChanged,
    EventEnvelope,
    OrderAssigned,
    OrderCreated,
    OrderReleased,
    OrderStatusChanged,
)
from common.outbox import write_event

from app.db.models import Courier, Order, OutboxEvent, StatusHistory
from app.modules.couriers.repository import CourierRepository
from app.modules.couriers.shift_rules import resolve_shift_status
from app.modules.orders.geocoder import DispatchGeocoder, get_geocoder
from app.modules.orders.pricing import calculate_price
from app.modules.orders.repository import (
    ACTIVE_CLIENT_STATUSES,
    EDITABLE_STATUSES,
    HISTORY_CLIENT_STATUSES,
    OrderRepository,
)
from app.modules.orders.snapshot import build_order_snapshot
from app.modules.orders.schemas import (
    AddressInput,
    CreateOrderRequest,
    ParticipantResponse,
    QuoteRequest,
    UpdateOrderRequest,
)
from app.modules.orders.status_machine import TransitionError, transition

# Роли, которым разрешено менять содержимое заказа до «Забран».
_EDIT_ROLES = (Role.CLIENT.value, Role.ADMIN.value)


class OrderNotFoundError(Exception):
    """Заказ не найден или вызывающий не является его участником (→ 404)."""


class CourierNotFoundError(Exception):
    """Курьера с таким courier_id нет в core.couriers (→ 404 для dispatch).

    Важная разница с FK-violation: несуществующий courier_id в Postgres без
    этой проверки дал бы 500 → dispatch ушёл бы в бесконечные ретраи. 404
    dispatch трактует как NOT_FOUND и просто пропускает попытку.
    """


class AccessDeniedError(Exception):
    """Роль/профиль не позволяют читать/менять заказ этим эндпойнтом (→ 403)."""


class StatusConflictError(Exception):
    """Конфликт статуса: заказ уже не в том статусе или переход запрещён (→ 409).

    Тело ошибки — контракт из соглашения internal-api: {code, current_status, reason}.
    """

    def __init__(self, code: str, current_status: OrderStatus, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.current_status = current_status
        self.reason = reason


class OrderService:
    """Жизненный цикл заказа: создание, списки, изменение, отмена,
    назначение/снятие, статусы курьером, проверка участника."""

    def __init__(self, session, geocoder: DispatchGeocoder | None = None) -> None:
        self.session = session
        self.orders = OrderRepository(session)
        self.couriers = CourierRepository(session)
        # Геокодер внедряется FastAPI-зависимостью (get_geocoder) в api-слое;
        # при прямом создании сервиса берём общий клиент процесса.
        self._geocoder = geocoder

    def _get_geocoder(self) -> DispatchGeocoder:
        return self._geocoder if self._geocoder is not None else get_geocoder()

    async def _resolve_address(self, addr: AddressInput) -> Address:
        """AddressInput → Address (common) с гарантированными координатами.

        Координаты пришли (карта/старый клиент) — не трогаем; иначе запрос
        в геокодер dispatch. Вызывать ДО транзакции/блокировки строки:
        сетевой вызов не должен держать блокировки БД, а ошибка геокодера
        не оставляет частичных записей.
        """
        if addr.lat is not None and addr.lon is not None:
            return Address(
                text=addr.text, lat=addr.lat, lon=addr.lon, extra=addr.extra
            )
        lat, lon = await self._get_geocoder().geocode(addr.text)
        return Address(text=addr.text, lat=lat, lon=lon, extra=addr.extra)

    async def _resolve_order_addresses(
        self, pickup: AddressInput, dropoff: AddressInput
    ) -> tuple[Address, Address]:
        return (
            await self._resolve_address(pickup),
            await self._resolve_address(dropoff),
        )

    async def _flush_and_refresh(self, order: Order) -> None:
        """Прогнать изменения UPDATE-ом и перечитать серверные значения
        (updated_at проставляется onupdate=func.now() в момент UPDATE).
        Без перечитывания атрибут протухает после коммита, и сборка
        ответа упадёт на ленивом SELECT в async-сессии.
        Вызывается до session.commit()."""
        await self.session.flush()
        await self.session.refresh(order)

    async def _courier_user_id(self, courier_id: int | None) -> int | None:
        """users.id курьера по couriers.id — обратный маппинг для notify.

        courier_user_id в событиях обязан быть users.id (courier_id в БД —
        couriers.id; notify не должен угадывать). Профиль не найден → None:
        курьерские уведомления не создаются, ошибок и падений нет.
        """
        if courier_id is None:
            return None
        profile = await self.couriers.get_profile_by_id(courier_id)
        return profile.user_id if profile else None

    # ------------------------------------------------------------------
    # Чтение: карточка и списки
    # ------------------------------------------------------------------

    async def get_for_user(self, order_id: int, user_id: int, role: str) -> Order:
        """Карточка заказа для участника. Иначе OrderNotFoundError/AccessDeniedError."""
        if role == Role.ADMIN.value:
            order = await self.orders.get_by_id(order_id)
            if order is None:
                raise OrderNotFoundError
            return order

        if role == Role.CLIENT.value:
            order = await self.orders.get_by_id(order_id)
            if order is None or order.client_id != user_id:
                raise OrderNotFoundError
            return order

        if role == Role.COURIER.value:
            profile = await self.couriers.get_profile_by_user_id(user_id)
            if profile is None:
                # JWT с ролью courier есть, а профиля в core.couriers нет —
                # неучтённый курьер, данные заказов ему не отдаём.
                raise AccessDeniedError("Courier profile not found")
            order = await self.orders.get_by_id(order_id)
            if order is None or order.courier_id != profile.id:
                raise OrderNotFoundError
            return order

        raise AccessDeniedError("Role not allowed")

    async def list_orders(
        self,
        user_id: int,
        role: str,
        *,
        scope: str | None,
        status_filter: OrderStatus | None,
        page: int,
        page_size: int,
    ) -> tuple[list[Order], int]:
        """Список заказов: клиент — только свои, админ — все, курьер — 403.

        scope: 'active' (в работе) | 'history' (завершённые) | без значения — все.
        Фильтр ?status= уточняет статус внутри скоупа. «Клиент видит только
        свои» — проверка прав здесь, в service-слое, а не в запросе.
        """
        statuses = None
        if scope == "active":
            statuses = list(ACTIVE_CLIENT_STATUSES)
        elif scope == "history":
            statuses = list(HISTORY_CLIENT_STATUSES)

        if role == Role.CLIENT.value:
            return await self.orders.list_by_client(
                user_id,
                statuses=statuses,
                status=status_filter,
                page=page,
                page_size=page_size,
            )
        if role == Role.ADMIN.value:
            return await self.orders.list_all(
                statuses=statuses,
                status=status_filter,
                page=page,
                page_size=page_size,
            )
        # У курьера свой эндпойнт GET /v1/couriers/orders (активные,
        # назначенные ему) — общий список заказов ему закрыт.
        raise AccessDeniedError("Role not allowed on order list")

    # ------------------------------------------------------------------
    # Создание и расчёт
    # ------------------------------------------------------------------

    async def quote(self, req: QuoteRequest):
        """Предпросмотр стоимости/ETA без записи в БД (мобильная форма).

        Адреса без координат геокодируются так же, как при создании заказа;
        при ошибке геокодера исключение уходит в api-слой (422/503).
        """
        pickup, dropoff = await self._resolve_order_addresses(
            req.pickup, req.dropoff
        )
        return calculate_price(pickup, dropoff, req.parcel.size)

    async def create_order(self, req: CreateOrderRequest, user_id: int) -> Order:
        """Создание заказа клиентом: заказ + журнал + order.created — ОДНОЙ транзакцией.

        Адреса резолвятся в (text, lat, lon) ДО создания строки заказа: если
        координаты не переданы, core спрашивает геокодер dispatch (M8);
        ошибка геокодера не оставляет ни заказа, ни истории, ни события.

        После flush/refresh у заказа есть id и created_at, поэтому снимок
        (OrderSnapshot) собирается уже с реальными значениями. Откат любой
        части — не остаётся ни строки заказа, ни истории, ни события.
        """
        pickup, dropoff = await self._resolve_order_addresses(
            req.pickup, req.dropoff
        )
        order = Order(
            client_id=user_id,
            status=OrderStatus.CREATED,
            pickup=pickup.model_dump(),
            dropoff=dropoff.model_dump(),
            parcel=req.parcel.model_dump(),
            recipient=req.recipient.model_dump(),
            comment=req.comment,
        )
        self.orders.add(order)
        await self.session.flush()      # id заказа
        await self.session.refresh(order)  # created_at (server_default)

        self.orders.add_history(
            StatusHistory(
                order_id=order.id,
                from_status=None,
                to_status=OrderStatus.CREATED,
                initiator=Initiator.CLIENT,
                initiator_id=user_id,
            )
        )
        write_event(
            self.session,
            OutboxEvent,
            EventEnvelope.wrap(
                OrderCreated(order=build_order_snapshot(order)),
                "core",
            ),
        )
        await self.session.commit()  # заказ + журнал + событие — атомарно
        return order

    # ------------------------------------------------------------------
    # Изменение и отмена
    # ------------------------------------------------------------------

    async def update_order(
        self, order_id: int, user_id: int, role: str, req: UpdateOrderRequest
    ) -> Order:
        """Изменение содержимого заказа (PATCH) до статуса «Забран».

        Кто может: клиент-владелец и админ; после «Забран» — 409 (посылка
        уже у курьера). Строка читается SELECT ... FOR UPDATE: правка адреса
        не может пересечься с параллельным назначением (assign держит ту же
        блокировку) — PATCH и отмена видят уже актуальный статус, а не
        прочитанный до чужого коммита. Событие не публикуем: контракта
        order.updated нет, придумывать изменения контракта без PR в common
        нельзя. Адреса без координат геокодируются ДО блокировки строки
        (сеть не держит FOR UPDATE; статус всё равно перепроверяется под
        блокировкой).
        """
        pickup = (
            await self._resolve_address(req.pickup)
            if req.pickup is not None
            else None
        )
        dropoff = (
            await self._resolve_address(req.dropoff)
            if req.dropoff is not None
            else None
        )
        order = await self.orders.get_by_id_for_update(order_id)
        if order is None:
            raise OrderNotFoundError
        self._check_edit_access(order, user_id, role)

        if order.status not in EDITABLE_STATUSES:
            raise StatusConflictError(
                code="order_not_editable",
                current_status=order.status,
                reason="Order can be edited only before pickup",
            )

        if pickup is not None:
            order.pickup = pickup.model_dump()
        if dropoff is not None:
            order.dropoff = dropoff.model_dump()
        if req.parcel is not None:
            order.parcel = req.parcel.model_dump()
        if req.recipient is not None:
            order.recipient = req.recipient.model_dump()
        if req.comment is not None:
            order.comment = req.comment
        await self._flush_and_refresh(order)
        await self.session.commit()
        return order

    async def cancel_order(
        self, order_id: int, user_id: int, role: str, reason: str
    ) -> Order:
        """Отмена с обязательной причиной: клиент — свой заказ до «Забран»,
        админ — любой, кроме «Доставлен». История + order.status_changed — одной транзакцией.

        Строка блокируется SELECT ... FOR UPDATE (как в assign): сценарий
        «dispatch назначает курьера одновременно с отменой» — обе транзакции
        сериализуются на строке заказа, отмена видит уже `assigned` и пишет
        в историю переход assigned → cancelled, а не created → cancelled,
        пропуская назначенного курьера. Право на отмену при этом не меняется
        (до «Забран» — можно).
        """
        if role == Role.COURIER.value:
            # Курьер заказы не отменяет (статус-машина запрещает, но для
            # ясности ответа режем сразу 403, не 409).
            raise AccessDeniedError("Courier role required to cancel orders")

        order = await self.orders.get_by_id_for_update(order_id)
        if order is None:
            raise OrderNotFoundError
        if role == Role.CLIENT.value and order.client_id != user_id:
            raise OrderNotFoundError  # чужой заказ не раскрываем

        initiator = Initiator.ADMIN if role == Role.ADMIN.value else Initiator.CLIENT
        old_status = order.status
        try:
            order.status = transition(old_status, OrderStatus.CANCELLED, initiator)
        except TransitionError as e:
            raise StatusConflictError(
                code="invalid_transition",
                current_status=old_status,
                reason=str(e),
            ) from e

        # courier_user_id — users.id назначенного курьера для notify: при
        # отмене из assigned/picked_up/in_transit курьер должен получить
        # уведомление cancelled (planner выбирает его по снимку заказа).
        courier_user_id = await self._courier_user_id(order.courier_id)

        self.orders.add_history(
            StatusHistory(
                order_id=order.id,
                from_status=old_status,
                to_status=order.status,
                initiator=initiator,
                initiator_id=user_id,
                reason=reason,
            )
        )
        write_event(
            self.session,
            OutboxEvent,
            EventEnvelope.wrap(
                OrderStatusChanged(
                    order=build_order_snapshot(order, courier_user_id),
                    old_status=old_status,
                    new_status=order.status,
                    initiator=initiator,
                    comment=reason,
                ),
                "core",
            ),
        )
        # Задача 9: отмена заказа с курьером освобождает слот лимита —
        # busy→free той же транзакцией (как отказ/снятие).
        await self._recalc_courier_shift(
            order.courier_id, reason=f"order cancelled: {reason}"
        )
        await self._flush_and_refresh(order)
        await self.session.commit()
        return order

    # ------------------------------------------------------------------
    # Назначение /internal (dispatch) и снятие
    # ------------------------------------------------------------------

    async def assign_order(
        self,
        order_id: int,
        courier_id: int,
        initiator: Initiator,
        initiator_id: int | None = None,
    ) -> Order:
        """POST /internal/orders/{id}/assign: created → assigned + courier_id.

        Обе строки — заказа и профиля курьера — блокируются SELECT ... FOR
        UPDATE: два параллельных assign дадут ровно один 200, второй увидит
        не-created и получит 409 (НЭ7); проверка смены/лимита не гоняется
        с параллельным назначением того же курьера (защита от гонки
        «между /available и /assign курьер ушёл со смены / набрал лимит»).

        Валидации ДО каких-либо записей — отказ не оставляет ни изменения
        заказа, ни status_history, ни outbox_events (всё до мутации):
        1. заказ существует и в статусе created — иначе 404/409;
        2. initiator=system не назначает is_test и auto_assign_disabled
           (НЭ8/ФТ-44) — 409 order_not_assignable; admin (ручное
           переназначение) может назначать и их;
        3. курьер существует — иначе 404 (CourierNotFoundError), а не 500
           от FK-violation: dispatch по 404 не уходит в ретраи;
        4. курьер на смене (shift_status в free/busy — ending и off новых
           заказов не получают) и не превышен лимит
           активных заказов (assigned/picked_up/in_transit <
           max_active_orders) — иначе 409 с телом контракта.

        initiator_id — users.id инициатора-человека (админ при ручном
        переназначении передаст свой id; dispatch ходит с system и не
        передаёт ничего).

        Назначение, запись журнала и order.assigned — одной транзакцией.
        """
        order = await self.orders.get_by_id_for_update(order_id)
        if order is None:
            raise OrderNotFoundError

        if order.status != OrderStatus.CREATED:
            # Контракт: 409 {code, current_status, reason}.
            raise StatusConflictError(
                code="order_not_assignable",
                current_status=order.status,
                reason="Order is not in 'created' status",
            )

        if initiator == Initiator.SYSTEM and (
            order.is_test or order.auto_assign_disabled
        ):
            # НЭ8/ФТ-44: тестовые заказы и «после ручного переназначения»
            # в автоназначение не попадают (dispatch фильтрует их и в
            # pending, здесь — вторая линия защиты).
            raise StatusConflictError(
                code="order_not_assignable",
                current_status=order.status,
                reason="Order is not auto-assignable (is_test or auto_assign_disabled)",
            )

        courier, active_orders = await self._validate_courier_for_assign(
            courier_id, current_status=order.status
        )
        self._write_assignment(
            order, courier, initiator=initiator, initiator_id=initiator_id
        )
        # Задача 9: назначение могло заполнить лимит — free→busy той же
        # транзакцией (active_orders уже посчитан валидацией, +1 за этот заказ).
        await self._recalc_courier_shift(
            courier_id,
            active_orders + 1,
            reason="auto-assign: active orders limit reached",
        )
        await self._flush_and_refresh(order)
        await self.session.commit()
        return order

    async def release_order(
        self,
        order_id: int,
        courier_id: int,
        reason: str,
        initiator_id: int | None = None,
        initiator: Initiator = Initiator.COURIER,
    ) -> Order:
        """Снятие курьера с заказа (по умолчанию — отказ курьера): assigned → created.

        Отказ возможен только до «Забран» (посылка ещё у отправителя).
        Инициатор по умолчанию — сам курьер (Initiator.COURIER): статус-машина
        разрешает ему assigned → created, а notify по initiator == "courier"
        не шлёт отказавшемуся курьеру уведомление «заказ снят с вас»
        (клиенту order_removed при этом уходит). initiator_id — users.id
        отказавшегося курьера для журнала status_history.

        initiator=admin — ручное снятие из модуля admin (не используется
        напрямую: там для этого release_courier_assigned_orders/reassign_order,
        но переход семантически тот же, и статус-машина его разрешает).
        """
        order = await self.orders.get_by_id_for_update(order_id)
        if order is None or order.courier_id != courier_id:
            # Чужой/несуществующий заказ не раскрываем (404).
            raise OrderNotFoundError

        if order.status != OrderStatus.ASSIGNED:
            raise StatusConflictError(
                code="order_not_refusable",
                current_status=order.status,
                reason="Refuse is allowed only before pickup",
            )

        previous_courier_id = await self._release_locked(
            order, initiator=initiator, initiator_id=initiator_id, reason=reason
        )
        # Задача 9: отказ освобождает слот лимита — busy→free той же транзакции.
        await self._recalc_courier_shift(
            previous_courier_id, reason=f"order released: {reason}"
        )
        await self._flush_and_refresh(order)
        await self.session.commit()
        return order

    # ------------------------------------------------------------------
    # Админские операции (M5, задачи 12–13): ручное переназначение
    # и снятие заказов при блокировке курьера. Модуль admin только
    # вызывает эти методы — мутация заказа живёт здесь (см. README core).
    # ------------------------------------------------------------------

    async def reassign_order(
        self,
        order_id: int,
        new_courier_id: int,
        *,
        reason: str,
        admin_user_id: int | None = None,
    ) -> tuple[Order, int | None]:
        """Ручное переназначение администратором (M5, ФТ-44) — атомарно.

        Сценарии:
        - created  → сразу назначение новому курьеру;
        - assigned → снятие старого (order.released, initiator=admin,
          previous_courier_id) + назначение новому (order.assigned,
          initiator=admin).
        После ручного переназначения auto_assign_disabled=True (ФТ-44):
        очередь автоназначения заказ больше не трогает — курьер выбран
        администратором; если новый курьер откажется, заказ будет ждать
        следующего ручного решения (см. assign: system его не назначит,
        /internal/orders/pending его не отдаст).

        Порядок (все проверки ДО первой мутации — отказ ничего не меняет):
        1. заказ существует, статус created|assigned — иначе 404/409
           order_not_reassignable («Забран»/«В пути» снять нельзя, конечные —
           тем более);
        2. «новый == текущему» — 409 same_courier;
        3. новый курьер существует/на смене/лимит не полон — 404/409
           (тот же контракт ошибок, что и у /internal assign);
        4. снятие (если назначен) + auto_assign_disabled + назначение —
           ОДНОЙ транзакцией: две записи журнала, два события, пересчёт
           смен обоих курьеров (у старого слот освободился, у нового —
           занят).

        Возвращает (обновлённый заказ, previous_courier_id | None).
        """
        order = await self.orders.get_by_id_for_update(order_id)
        if order is None:
            raise OrderNotFoundError

        if order.status not in (OrderStatus.CREATED, OrderStatus.ASSIGNED):
            raise StatusConflictError(
                code="order_not_reassignable",
                current_status=order.status,
                reason="Reassign is allowed only for 'created' or 'assigned' orders",
            )

        if order.status == OrderStatus.ASSIGNED and order.courier_id == new_courier_id:
            raise StatusConflictError(
                code="same_courier",
                current_status=order.status,
                reason="Order is already assigned to this courier",
            )

        # Профили старого и нового курьера блокируем в каноническом порядке id:
        # _recalc_courier_shift тоже берёт лок профиля, а два параллельных
        # переназначения с разными заказами не должны взаимно блокироваться
        # (A→B и B→A). Строка заказа уже заблокирована выше.
        if order.status == OrderStatus.ASSIGNED and order.courier_id is not None:
            for cid in sorted({order.courier_id, new_courier_id}):
                await self.couriers.get_profile_by_id_for_update(cid)

        # Валидация нового курьера ДО снятия старого: отказ (404/409) не
        # должен оставлять заказ снятым «в никуда».
        courier, active_orders = await self._validate_courier_for_assign(
            new_courier_id, current_status=order.status
        )

        previous_courier_id: int | None = None
        if order.status == OrderStatus.ASSIGNED:
            previous_courier_id = await self._release_locked(
                order,
                initiator=Initiator.ADMIN,
                initiator_id=admin_user_id,
                reason=reason,
            )
            # У старого курьера освободился слот — busy→free той же транзакции.
            await self._recalc_courier_shift(
                previous_courier_id, reason=f"order reassigned: {reason}"
            )

        # ФТ-44: после ручного выбора администратора автоназначение заказ
        # не трогает. Пишется ДО order.assigned — в событии флаг уже True,
        # подписчики (dispatch) видят согласованное состояние.
        order.auto_assign_disabled = True
        self._write_assignment(
            order, courier, initiator=Initiator.ADMIN, initiator_id=admin_user_id
        )
        # У нового курьера слот занят — free→busy при заполнении лимита.
        await self._recalc_courier_shift(
            new_courier_id,
            active_orders + 1,
            reason="manual reassign: active orders limit reached",
        )
        await self._flush_and_refresh(order)
        await self.session.commit()
        return order, previous_courier_id

    async def release_courier_assigned_orders(
        self,
        courier_id: int,
        *,
        reason: str,
        initiator_id: int | None = None,
        commit: bool = True,
    ) -> list[Order]:
        """Снять с курьера ВСЕ заказы в статусе «Назначен» (блокировка админом).

        «Забран»/«В пути» не трогаются: посылка уже у курьера, и
        статус-машина не выводит их в «Создан» — эти заказы остаются за
        курьером (как при end_shift), админ разбирается с ними вручную.
        Каждый снимаемый заказ: assigned → created + запись журнала +
        order.released (initiator=admin, reason) — notify превратит это в
        уведомление клиентам «заказ снят с курьера».

        commit=False — транзакцией владеет вызывающий: блокировка
        пользователя в модуле admin пишет users.status в той же сессии и
        коммитит один раз — «пользователь заблокирован» и «его заказы
        возвращены в 'Создан'» либо случаются вместе, либо не случаются
        вообще (НЭ7: полузаписей нет). После снятий смена курьера
        пересчитывается тем же коммитом (busy→free).
        """
        orders = await self.orders.list_assigned_by_courier_for_update(courier_id)
        released: list[Order] = []
        for order in orders:
            await self._release_locked(
                order,
                initiator=Initiator.ADMIN,
                initiator_id=initiator_id,
                reason=reason,
            )
            released.append(order)
        if released:
            # Пересчёт ПОСЛЕ снятия: _recalc_courier_shift сам делает flush
            # и считает уже свежий набор активных заказов.
            await self._recalc_courier_shift(
                courier_id, reason=f"courier blocked: {reason}"
            )
            await self.session.flush()
        if commit:
            await self.session.commit()
        return released

    # ------------------------------------------------------------------
    # Статусы курьером
    # ------------------------------------------------------------------

    async def set_status_by_courier(
        self, order_id: int, courier_profile_id: int, target: OrderStatus, user_id: int
    ) -> Order:
        """Курьер переводит СВОЙ заказ: Забран → В пути → Доставлен.

        Пропуск перехода — 409 (статус-машина), время фиксирует сервер
        (created_at журнала и occurred_at события — now, не клиент).
        История: инициатор «Курьер»; событие order.status_changed — одной транзакцией.
        """
        order = await self.orders.get_by_id_for_update(order_id)
        if order is None or order.courier_id != courier_profile_id:
            raise OrderNotFoundError

        old_status = order.status
        try:
            order.status = transition(old_status, target, Initiator.COURIER)
        except TransitionError as e:
            raise StatusConflictError(
                code="invalid_transition",
                current_status=old_status,
                reason=str(e),
            ) from e

        # users.id курьера в событии (notify): у заказа courier_id — couriers.id,
        # поэтому резолвим профиль и берём couriers.user_id.
        courier_user_id = await self._courier_user_id(order.courier_id)

        self.orders.add_history(
            StatusHistory(
                order_id=order.id,
                from_status=old_status,
                to_status=order.status,
                initiator=Initiator.COURIER,
                initiator_id=user_id,
            )
        )
        write_event(
            self.session,
            OutboxEvent,
            EventEnvelope.wrap(
                OrderStatusChanged(
                    order=build_order_snapshot(order, courier_user_id),
                    old_status=old_status,
                    new_status=order.status,
                    initiator=Initiator.COURIER,
                    comment=None,
                ),
                "core",
            ),
        )
        # Задача 9: «Доставлен» освобождает слот лимита — busy→free той же
        # транзакцией. «Забран»/«В пути» счётчик не меняют — пересчёт
        # тихо не найдёт изменений (без события).
        await self._recalc_courier_shift(
            order.courier_id, reason=f"order {order.status.value}: slot freed"
        )
        await self._flush_and_refresh(order)
        await self.session.commit()
        return order

    # ------------------------------------------------------------------
    # /internal: очередь назначения, активные заказы, участник
    # ------------------------------------------------------------------

    async def pending_orders(self, limit: int = 50) -> list[dict]:
        """GET /internal/orders/pending: снимки заказов, ждущих курьера.

        Статус `created`, не тестовые (НЭ8), без отключённого автоназначения,
        старые первыми — это голова очереди для повторного обхода (ФТ-25).
        """
        orders = await self.orders.list_pending(limit=limit)
        return [build_order_snapshot(o).model_dump(mode="json") for o in orders]

    async def active_orders_by_courier(self, courier_id: int) -> list[dict]:
        """GET /internal/couriers/{id}/orders/active: активные заказы курьера
        (assigned/picked_up/in_transit) снимками — для построения маршрута (M8).

        courier_user_id в каждом снимке — users.id курьера (notify/интеграции);
        резолвим один раз, заказы у курьера все с одним и тем же courier_id.
        """
        courier_user_id = await self._courier_user_id(courier_id)
        orders = await self.orders.list_by_courier(courier_id)
        return [
            build_order_snapshot(o, courier_user_id).model_dump(mode="json")
            for o in orders
        ]

    async def participant(self, order_id: int, user_id: int, role: str) -> ParticipantResponse:
        """GET /internal/orders/{id}/participant: проверка участника (M10, WS).

        ВАЖНО (соглашение internal-api): user_id — всегда core.users.id (claim sub),
        а заказ хранит couriers.id в orders.courier_id; для роли courier ядро
        резолвит профиль по couriers.user_id и сравнивает уже с ним.
        client_id/courier_id могут быть NULL (партнёрский/неназначенный заказ) —
        это is_participant=false, а не 404. «Не участник» — штатный 200.
        """
        order = await self.orders.get_by_id(order_id)
        if order is None:
            raise OrderNotFoundError

        if role == Role.ADMIN.value:
            is_participant = True
        elif role == Role.CLIENT.value:
            is_participant = order.client_id == user_id
        else:  # courier
            profile = await self.couriers.get_profile_by_user_id(user_id)
            is_participant = profile is not None and profile.id == order.courier_id

        return ParticipantResponse(
            is_participant=is_participant,
            courier_id=order.courier_id,  # couriers.id — тот же, что в orders.courier_id
            status=order.status,
        )

    # ------------------------------------------------------------------
    # Внутренние хелперы
    # ------------------------------------------------------------------

    async def _validate_courier_for_assign(
        self, courier_id: int, *, current_status: OrderStatus
    ) -> tuple[Courier, int]:
        """Профиль курьера под FOR UPDATE + проверки смены/лимита.

        Общая часть assign (/internal, dispatch) и ручного переназначения
        (admin): 404 CourierNotFoundError, если профиля нет (а не 500 от
        FK-violation), 409 courier_off_shift / courier_limit_reached по
        контракту. Возвращает (профиль, активных заказов) — счётчик уже
        посчитан валидацией и годится для пересчёта смены (+1 за этот заказ).

        Кандидат — только free/busy (репорт Макара): ending («заканчивает
        смену») и off не получают новых заказов. Прежняя проверка «не off»
        пропускала бы ending при смене на «доезд»: теперь оба статуса
        дают 409 courier_off_shift — protection от гонки «курьер ушёл в
        ending между /available и /assign».
        """
        courier = await self.couriers.get_profile_by_id_for_update(courier_id)
        if courier is None:
            # Без проверки Postgres дал бы FK violation → 500, а dispatch
            # по 5xx уходит в GatewayUnavailable и бесконечные ретраи.
            raise CourierNotFoundError

        if courier.shift_status not in (ShiftStatus.FREE, ShiftStatus.BUSY):
            raise StatusConflictError(
                code="courier_off_shift",
                current_status=current_status,
                reason="Courier is off shift",
            )

        active_orders = await self.orders.count_active_by_courier(courier_id)
        if active_orders >= courier.max_active_orders:
            raise StatusConflictError(
                code="courier_limit_reached",
                current_status=current_status,
                reason=(
                    f"Courier already has {active_orders} active orders "
                    f"(max {courier.max_active_orders})"
                ),
            )
        return courier, active_orders

    def _write_assignment(
        self,
        order: Order,
        courier: Courier,
        *,
        initiator: Initiator,
        initiator_id: int | None,
    ) -> None:
        """created → assigned + запись журнала + order.assigned (без коммита).

        Строка заказа и профиль курьера уже заблокированы и валидированы.
        НЕ коммитит и НЕ пересчитывает смену: вызывающий метод владеет
        транзакцией и решает, что в неё ещё входит (у переназначения —
        снятие старого курьера и пересчёт смен обоих).
        """
        old_status = order.status
        order.status = transition(old_status, OrderStatus.ASSIGNED, initiator)
        order.courier_id = courier.id
        # users.id назначенного курьера для order.assigned / OrderSnapshot (notify):
        # courier_id в событии — couriers.id, courier_user_id — users.id.
        courier_user_id = courier.user_id

        self.orders.add_history(
            StatusHistory(
                order_id=order.id,
                from_status=old_status,
                to_status=order.status,
                initiator=initiator,
                initiator_id=initiator_id,
            )
        )
        # Снимок собирается ПОСЛЕ мутации: courier_id уже в заказе и в событии.
        write_event(
            self.session,
            OutboxEvent,
            EventEnvelope.wrap(
                OrderAssigned(
                    order=build_order_snapshot(order, courier_user_id),
                    courier_id=courier.id,
                    initiator=initiator,
                ),
                "core",
            ),
        )

    async def _release_locked(
        self,
        order: Order,
        *,
        initiator: Initiator,
        initiator_id: int | None,
        reason: str,
    ) -> int:
        """Снять назначенного курьера с УЖЕ заблокированной строки заказа.

        Общая часть отказа курьера, снятия при блокировке и переназначения:
        переход assigned → created (статус-машина), courier_id → None,
        запись журнала и событие order.released. НЕ коммитит и НЕ
        пересчитывает смену — транзакцией владеет вызывающий метод
        (у переназначения в ней ещё назначение новому курьеру).

        Возвращает previous_courier_id (couriers.id снимаемого).
        """
        if order.status != OrderStatus.ASSIGNED or order.courier_id is None:
            # Защита от вызова не с того статуса: переход assigned → created
            # один, и его правила держит статус-машина.
            raise TransitionError(
                f"Снять курьера можно только с заказа в статусе 'assigned', "
                f"получен {order.status.value!r}"
            )

        old_status = order.status
        previous_courier_id = order.courier_id
        # users.id снимаемого курьера для order.released (notify):
        # previous_courier_id — couriers.id, previous_courier_user_id — users.id.
        previous_courier_user_id = await self._courier_user_id(previous_courier_id)
        order.status = transition(old_status, OrderStatus.CREATED, initiator)
        order.courier_id = None  # заказ возвращается в очередь назначений

        self.orders.add_history(
            StatusHistory(
                order_id=order.id,
                from_status=old_status,
                to_status=order.status,
                initiator=initiator,
                initiator_id=initiator_id,
                reason=reason,
            )
        )
        write_event(
            self.session,
            OutboxEvent,
            EventEnvelope.wrap(
                OrderReleased(
                    order=build_order_snapshot(order),  # курьера уже нет → courier_user_id=None
                    previous_courier_id=previous_courier_id,
                    previous_courier_user_id=previous_courier_user_id,
                    initiator=initiator,
                    reason=reason,
                ),
                "core",
            ),
        )
        return previous_courier_id

    async def _recalc_courier_shift(
        self, courier_id: int | None, active_orders: int | None = None, *, reason: str
    ) -> None:
        """Пересчитать смену курьера по лимиту активных заказов (задача 9).

        Вызывается в ТОЙ ЖЕ транзакции, что и мутация заказа (до commit):
        free↔busy и courier.shift_changed пишутся атомарно с изменением
        заказа — событие не может «перегнать» назначение или отстать от него.
        Правило — чистая функция shift_rules.resolve_shift_status: off не
        трогается (вышедший со смены не «занятее» от назначения), free/busy
        считаются от счётчика активных заказов против max_active_orders,
        а ending при обнулении счётчика (последний активный заказ доставлен/
        отменён/снят) сам переходит в off — смена «заканчивающего»
        закрывается без повторного нажатия кнопки (репорт Макара).

        active_orders: если мутация его уже посчитала (assign валидировал
        лимит) — передаётся готовым; иначе (release/статусы/отмена) —
        одним запросом count_active_by_courier. Профиль не найден или
        курьера в заказе нет — тихо пропускаем: «мёртвый» courier_id не
        должен ронять мутацию заказа.

        Событие публикуется ТОЛЬКО при реальном изменении статуса: обычный
        путь (лимит далеко не полон) не спамит shift_changed на каждый
        assign — см. идемпотентность _apply_shift в CourierService.

        Профиль читается под FOR UPDATE (как в assign и shift/start|end):
        иначе два параллельных завершения последних активных заказов оба
        видят «ещё один активный» и оставляют курьера в ending с нулём
        заказов, а параллельный shift/start может быть перезаписан
        устаревшим пересчётом. Лок профиля сериализует пересчёт смены.
        """
        if courier_id is None:
            return
        profile = await self.couriers.get_profile_by_id_for_update(courier_id)
        if profile is None:
            return
        if active_orders is None:
            # Сессия с autoflush=False: мутация заказа (courier_id=None,
            # status=delivered/cancelled) ещё не в БД — без flush счётчик
            # увидел бы СТАРЫЙ набор активных заказов и пересчитал смену
            # по данным до мутации. Flush не коммитит: откат всей транзакции
            # по-прежнему откатывает всё.
            await self.session.flush()
            active_orders = await self.orders.count_active_by_courier(courier_id)

        target = resolve_shift_status(
            profile.shift_status, active_orders, profile.max_active_orders
        )
        if target == profile.shift_status:
            return  # free→free / busy→busy / off→off — без события

        profile.shift_status = target
        write_event(
            self.session,
            OutboxEvent,
            EventEnvelope.wrap(
                CourierShiftChanged(
                    courier_id=profile.id,
                    shift_status=target,
                    reason=reason,
                ),
                "core",
            ),
        )

    def _check_edit_access(self, order: Order, user_id: int, role: str) -> None:
        """PATCH: клиент-владелец или админ. Курьер — 403, чужой заказ — 404."""
        if role == Role.COURIER.value:
            raise AccessDeniedError("Courier role cannot edit orders")
        if role not in _EDIT_ROLES:
            raise AccessDeniedError("Role not allowed")
        if role == Role.CLIENT.value and order.client_id != user_id:
            raise OrderNotFoundError
