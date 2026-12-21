"""
Слой логики модуля admin (M5 — задачи 12–13 плана).

Модерация заявок, блокировка, ручное переназначение, проблемные заказы,
дашборд, поиск и история. Данные берёт только через repository.py
(свой + репозитории orders/couriers, как это делает OrderService).

Мутации заказа — только через OrderService: модуль orders — единственный,
кто меняет заказ (инвариант README core), админ лишь «нажимает кнопку»:
- ручное переназначение — OrderService.reassign_order (снятие + назначение
  + auto_assign_disabled одной транзакцией, ФТ-44);
- блокировка курьера — release_courier_assigned_orders(commit=False) той
  же транзакцией, что и users.status: «заблокирован» и «заказы возвращены
  в 'Создан'» либо случаются вместе, либо не случаются вообще;
- отмена админом — существующий POST /v1/orders/{id}/cancel (модуль orders
  уже допускает роль admin на любом статусе, кроме «Доставлен») — дубля
  здесь нет намеренно.

Заявка курьера = user с role=courier, зарегистрированный со статусом
'pending' и профилем в core.couriers (план М1 + репорт Паши: регистрация
теперь создаёт пару «пользователь + профиль» одной транзакцией).
Одобрение включает пользователя (users.status → 'active'); reject —
'rejected' с удалением созданного регистрацией профиля. Легаси-заявки
('active' без профиля — созданы до правки регистрации) одобряются
созданием профиля, как раньше (видны в списке, не теряются при деплое).

Свежесть гео для «проблемных» — tracking-клиент positions (как degraded у
/internal/couriers/available): «свежей точки нет» = «нет гео курьера»
(план: > 10 минут). Недоступность tracking — не 500: заказ помечается
no_courier_geo, диспетчер видит и решает.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from app.config import PROBLEM_CREATED_MINUTES
from app.db.models import Courier, Order, Partner, StatusHistory, User
from app.modules.admin.repository import AdminRepository
from app.modules.admin.routing import DispatchRouting
from app.modules.admin.schemas import (
    CourierModerationResponse,
    OrderRouteResponse,
    PartnerModerationResponse,
)
from app.modules.couriers.positions import TrackingPositions
from app.modules.couriers.repository import CourierRepository
from app.modules.orders.repository import (
    ACTIVE_CLIENT_STATUSES,
    OrderRepository,
    as_utc,
)
from app.modules.orders.service import OrderService
from common.enums import OrderStatus, Role, ShiftStatus
from sqlalchemy import func, select

log = logging.getLogger(__name__)

# Коды причин «проблемного заказа» — контракт для admin-web (Паша, блок 5).
REASON_NO_COURIER = "no_courier"          # «Создан» > PROBLEM_CREATED_MINUTES без курьера
REASON_EXPECTED_AT_OVERDUE = "expected_at_overdue"  # просрочено ожидаемое время
REASON_NO_GEO = "no_courier_geo"          # нет свежего положения курьера (tracking)

# Строковые статусы User/Partner — словарь значений см. в моделях
# (в common.enums их нет, чтобы не плодить копии: правило «один источник»).
_USER_ACTIVE = "active"
_USER_PENDING = "pending"
_USER_BLOCKED = "blocked"
_USER_REJECTED = "rejected"
_PARTNER_PENDING = "pending"
_PARTNER_ACTIVE = "active"
_PARTNER_BLOCKED = "blocked"
_PARTNER_REJECTED = "rejected"


class AdminNotFoundError(Exception):
    """Объект модерации не найден (→ 404)."""


class AdminConflictError(Exception):
    """Недопустимое действие над объектом (→ 409 {code, reason})."""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


class AdminService:
    """Модерация заявок, блокировки, дашборд, проблемные заказы, поиск."""

    def __init__(self, session) -> None:
        self.session = session
        self.repo = AdminRepository(session)
        self.couriers = CourierRepository(session)
        self.orders = OrderRepository(session)
        # Мутации заказа — только через orders (см. докстринг модуля).
        self.orders_service = OrderService(session)

    # ------------------------------------------------------------------
    # Заявки курьеров (задача 12)
    # ------------------------------------------------------------------

    async def list_pending_couriers(self) -> list[User]:
        """Заявки курьеров на модерации (см. AdminRepository._pending_couriers_stmt)."""
        return await self.repo.list_pending_couriers()

    async def approve_courier(
        self, user_id: int, *, note: str | None = None, admin_id: int | None = None
    ) -> CourierModerationResponse:
        """Подтвердить заявку: users.status → 'active' (профиль уже есть).

        Регистрация курьера теперь сама создаёт профиль core.couriers
        («Не на смене», лимит 10) и ставит 'pending' (репорт Паши, план М1)
        — одобрение сводится к users.status='active': курьер открывает
        смену, попадает в автоназначение, заявка уходит из списка.

        Легаси-заявки ('active' без профиля — созданы до правки регистрации):
        approve создаёт профиль, как раньше. Повторный approve — 409
        already_approved: у одобренного ('active' + профиль) подтверждать
        нечего. 'rejected'/'blocked' — 409 invalid_user_status: отклонённая
        заявка не реанимируется, разблокировка — не для заявок.
        """
        user = await self.repo.get_user_for_update(user_id)
        if user is None:
            raise AdminNotFoundError("User not found")
        if user.role != Role.COURIER:
            raise AdminConflictError(
                "not_a_courier", "Only courier applications can be moderated"
            )

        profile = await self.couriers.get_profile_by_user_id(user_id)

        if user.status == _USER_ACTIVE and profile is not None:
            raise AdminConflictError(
                "already_approved", "Courier profile already exists"
            )
        if user.status not in (_USER_PENDING, _USER_ACTIVE):
            raise AdminConflictError(
                "invalid_user_status",
                f"User status is {user.status!r}, expected 'pending'",
            )

        if profile is None:
            # Легаси-заявка ('active' без профиля): создание профиля —
            # часть одобрения (прежняя семантика approve).
            profile = Courier(
                user_id=user_id,
                shift_status=ShiftStatus.OFF,
                max_active_orders=10,
            )
            self.session.add(profile)
            await self.session.flush()

        user.status = _USER_ACTIVE
        await self.session.commit()
        log.info(
            "admin: courier application approved (user_id=%s courier_id=%s "
            "admin_id=%s note=%r)",
            user_id, profile.id, admin_id, note,
        )
        return CourierModerationResponse(
            user_id=user_id,
            action="approved",
            user_status=user.status,
            courier_id=profile.id,
        )

    async def reject_courier(
        self, user_id: int, *, reason: str, admin_id: int | None = None
    ) -> CourierModerationResponse:
        """Отклонить заявку: users.status → 'rejected' + удалить профиль.

        Профиль новой заявке создан регистрацией; у отклонённого он не
        нужен — в core.couriers остаются только одобренные и ожидающие
        (у легаси-заявок профиля и так не было). Заказов у отклонённого
        быть не может: курьерские роуты закрыты guard-ом (403), автоназначение
        видит только 'active' — FK заказов не задет. Причина — в лог (аудит;
        контрактов событий для модерации нет, придумывать новые события
        без PR в common нельзя).
        """
        user = await self.repo.get_user_for_update(user_id)
        if user is None:
            raise AdminNotFoundError("User not found")
        if user.role != Role.COURIER:
            raise AdminConflictError(
                "not_a_courier", "Only courier applications can be moderated"
            )

        profile = await self.couriers.get_profile_by_user_id(user_id)

        if profile is not None and user.status == _USER_ACTIVE:
            raise AdminConflictError(
                "already_approved", "Approved courier cannot be rejected, block it"
            )
        if user.status not in (_USER_PENDING, _USER_ACTIVE):
            raise AdminConflictError(
                "invalid_user_status",
                f"User status is {user.status!r}, expected 'pending'",
            )

        if profile is not None:
            # Одной транзакцией со статусом: «отклонена» и «профиля нет»
            # либо случаются вместе, либо не случаются вообще.
            await self.session.delete(profile)
        user.status = _USER_REJECTED
        await self.session.commit()
        log.info(
            "admin: courier application rejected (user_id=%s admin_id=%s reason=%r)",
            user_id, admin_id, reason,
        )
        return CourierModerationResponse(
            user_id=user_id,
            action="rejected",
            user_status=user.status,
            courier_id=None,
        )

    # ------------------------------------------------------------------
    # Заявки партнёров (задача 12) + блокировка
    # ------------------------------------------------------------------

    async def list_pending_partners(self) -> list[Partner]:
        """Заявки партнёров (partners.status == 'pending')."""
        return await self.repo.list_pending_partners()

    async def _partner_transition(
        self,
        partner_id: int,
        *,
        action: str,
        allowed_from: tuple[str, ...],
        target: str,
        note: str | None = None,
    ) -> PartnerModerationResponse:
        """Общий переход статуса партнёра: 404/409 + UPDATE + аудит в лог."""
        partner = await self.repo.get_partner_for_update(partner_id)
        if partner is None:
            raise AdminNotFoundError("Partner not found")
        if partner.status not in allowed_from:
            raise AdminConflictError(
                "invalid_partner_status",
                f"Partner status is {partner.status!r}, "
                f"expected {' or '.join(allowed_from)}",
            )
        partner.status = target
        await self.session.commit()
        log.info(
            "admin: partner %s (partner_id=%s -> %r, note=%r)",
            action, partner_id, target, note,
        )
        return PartnerModerationResponse(
            partner_id=partner_id,
            action=action,
            partner_status=target,
        )

    async def approve_partner(
        self, partner_id: int, *, note: str | None = None
    ) -> PartnerModerationResponse:
        """Подтвердить партнёра: pending → active.

        Переключение ключа «Тестовый → Рабочий» — зона модуля partners
        (M4, задачи 14–15): там появится issuance ключей, идемпотентность
        и проверка X-API-Key по БД. Модерация меняет только статус.
        """
        return await self._partner_transition(
            partner_id, action="approved",
            allowed_from=(_PARTNER_PENDING,), target=_PARTNER_ACTIVE, note=note,
        )

    async def reject_partner(
        self, partner_id: int, *, reason: str
    ) -> PartnerModerationResponse:
        """Отклонить заявку партнёра: pending → rejected (причина — в лог)."""
        return await self._partner_transition(
            partner_id, action="rejected",
            allowed_from=(_PARTNER_PENDING,), target=_PARTNER_REJECTED, note=reason,
        )

    async def block_partner(self, partner_id: int, *, reason: str) -> PartnerModerationResponse:
        """Заблокировать партнёра: active → blocked (причина — в лог)."""
        return await self._partner_transition(
            partner_id, action="blocked",
            allowed_from=(_PARTNER_ACTIVE,), target=_PARTNER_BLOCKED, note=reason,
        )

    async def unblock_partner(self, partner_id: int, *, note: str | None = None) -> PartnerModerationResponse:
        """Разблокировать партнёра: blocked → active."""
        return await self._partner_transition(
            partner_id, action="unblocked",
            allowed_from=(_PARTNER_BLOCKED,), target=_PARTNER_ACTIVE, note=note,
        )

    # ------------------------------------------------------------------
    # Блокировка/разблокировка пользователей (задача 12)
    # ------------------------------------------------------------------

    async def block_user(
        self, user_id: int, reason: str, *, admin_id: int | None = None
    ) -> tuple[User, list[int]]:
        """Заблокировать пользователя: users.status → 'blocked'.

        Курьеру с профилем его заказы в «Назначен» возвращаются в «Создан»
        (order.released, initiator=admin — notify шлёт клиентам «заказ
        снят с курьера»). «Забран»/«В пути» остаются за курьером: посылка
        у него на руках, и статус-машина не выводит их в «Создан».

        Блокировка и снятие — ОДНОЙ транзакцией (commit=False у
        release_courier_assigned_orders): полузаписей нет. Повторная
        блокировка идемпотентна (200, released_orders пуст) — admin-web
        может спокойно ретраить кнопку.
        """
        user = await self.repo.get_user_for_update(user_id)
        if user is None:
            raise AdminNotFoundError("User not found")
        if user.role == Role.ADMIN:
            # Админов не блокируем: снять с самого себя право разблокировать —
            # верный способ потерять панель навсегда.
            raise AdminConflictError(
                "cannot_block_admin", "Admin users cannot be blocked"
            )
        if user.status == _USER_BLOCKED:
            return user, []  # идемпотентно
        if user.status != _USER_ACTIVE:
            raise AdminConflictError(
                "invalid_user_status",
                f"User status is {user.status!r}, expected 'active'",
            )

        user.status = _USER_BLOCKED
        released_ids: list[int] = []
        if user.role == Role.COURIER:
            profile = await self.couriers.get_profile_by_user_id(user_id)
            if profile is not None:
                released = await self.orders_service.release_courier_assigned_orders(
                    profile.id,
                    reason=f"courier blocked: {reason}",
                    initiator_id=admin_id,
                    commit=False,  # коммитит block_user вместе с users.status
                )
                released_ids = [o.id for o in released]
        await self.session.commit()
        log.info(
            "admin: user blocked (user_id=%s admin_id=%s reason=%r released=%s)",
            user_id, admin_id, reason, released_ids,
        )
        return user, released_ids

    async def unblock_user(
        self, user_id: int, *, note: str | None = None, admin_id: int | None = None
    ) -> User:
        """Разблокировать пользователя: blocked → active.

        Только 'blocked' → 'active': отклонённая заявка ('rejected')
        «разблокировкой» не реанимируется — модерация идёт через заявки.
        """
        user = await self.repo.get_user_for_update(user_id)
        if user is None:
            raise AdminNotFoundError("User not found")
        if user.status != _USER_BLOCKED:
            raise AdminConflictError(
                "invalid_user_status",
                f"User status is {user.status!r}, expected 'blocked'",
            )
        user.status = _USER_ACTIVE
        await self.session.commit()
        log.info(
            "admin: user unblocked (user_id=%s admin_id=%s note=%r)",
            user_id, admin_id, note,
        )
        return user

    # ------------------------------------------------------------------
    # Ручное переназначение (задача 12) — делегирует OrderService
    # ------------------------------------------------------------------

    async def reassign_order(
        self, order_id: int, new_courier_id: int, *, reason: str, admin_id: int | None
    ) -> tuple[Order, int | None]:
        """Ручное переназначение: вся мутация — в orders (см. докстринг модуля)."""
        return await self.orders_service.reassign_order(
            order_id, new_courier_id, reason=reason, admin_user_id=admin_id
        )

    # ------------------------------------------------------------------
    # Проблемные заказы (задача 13)
    # ------------------------------------------------------------------

    async def problematic_orders(
        self, positions: TrackingPositions | None = None
    ) -> list[tuple[Order, list[str]]]:
        """Проблемные заказы с кодами причин (могут быть несколько у одного).

        Критерии (не тестовые — НЭ8):
        - no_courier: «Создан» дольше PROBLEM_CREATED_MINUTES (env, по
          умолчанию 15) без курьера;
        - expected_at_overdue: незавершённый заказ с просроченным
          ожидаемым временем;
        - no_courier_geo: заказ в работе (assigned/picked_up/in_transit),
          у курьера нет свежего положения в tracking (TTL 60–120 с у
          tracking:pos:{id} — «свежей точки нет» и есть «> 10 минут не
          выходил в эфир» из плана).

        positions=None — проверка гео пропускается (сервисное использование
        без tracking); дашборд и список получают клиент positions как
        dependency (в тестах подменяется).
        """
        now = datetime.now(timezone.utc)
        stale_after = now - timedelta(minutes=PROBLEM_CREATED_MINUTES)

        result: dict[int, tuple[Order, list[str]]] = {}

        def _entry(order: Order) -> tuple[Order, list[str]]:
            entry = result.get(order.id)
            if entry is None:
                entry = (order, [])
                result[order.id] = entry
            return entry

        for order in await self.orders.list_created_without_courier():
            if as_utc(order.created_at) < stale_after:
                _entry(order)[1].append(REASON_NO_COURIER)

        for order in await self.orders.list_active_with_expected_at():
            if as_utc(order.expected_at) < now:
                _entry(order)[1].append(REASON_EXPECTED_AT_OVERDUE)

        if positions is not None:
            # Один HTTP-вызов tracking на курьера (не на заказ): курьер
            # без свежей точки отмечает ВСЕ свои заказы в работе.
            geo_cache: dict[int, bool] = {}
            for order in await self.orders.list_in_delivery():
                courier_id = order.courier_id
                assert courier_id is not None  # list_in_delivery гарантирует
                if courier_id not in geo_cache:
                    geo_cache[courier_id] = await positions.has_position(courier_id)
                if not geo_cache[courier_id]:
                    _entry(order)[1].append(REASON_NO_GEO)

        # Стабильный порядок (старые проблемы сверху) — дашборд/таблица
        # не «пляшут» между обновлениями.
        return sorted(result.values(), key=lambda pair: (pair[0].created_at, pair[0].id))

    # ------------------------------------------------------------------
    # Дашборд (задача 13)
    # ------------------------------------------------------------------

    async def dashboard(
        self, positions: TrackingPositions | None = None
    ) -> dict:
        """Числа для дашборда: заказы, курьеры, модерация, проблемные, среднее.

        Метрики заказов — по всем не-тестовым (НЭ8): активные/в пути/
        доставленные + среднее время доставки (только по «Доставлен»,
        задача 13: отменённые и незавершённые не учитываются).
        problematic_orders — тот же расчёт, что у списка проблемных
        (число и список не разъезжаются).
        """
        now = datetime.now(timezone.utc)
        counts: dict[OrderStatus, int] = {}
        for status, cnt in await self._orders_counts_by_status():
            key = status.value if hasattr(status, "value") else status
            counts[key] = int(cnt)

        orders_active = sum(
            counts.get(s.value, 0) for s in ACTIVE_CLIENT_STATUSES
        )
        shift_counts = await self.repo.count_couriers_by_shift_status()
        pending = (
            await self.repo.count_pending_couriers()
            + await self.repo.count_pending_partners()
        )
        problematic = await self.problematic_orders(positions)
        durations = await self.orders.delivered_durations()
        avg = (
            round(sum(d for _, d in durations) / len(durations), 1)
            if durations
            else None
        )
        return {
            "orders_active": orders_active,
            "orders_in_transit": counts.get(OrderStatus.IN_TRANSIT.value, 0),
            "orders_delivered": counts.get(OrderStatus.DELIVERED.value, 0),
            "couriers_free": shift_counts.get(ShiftStatus.FREE.value, 0),
            "couriers_busy": shift_counts.get(ShiftStatus.BUSY.value, 0),
            "couriers_ending": shift_counts.get(ShiftStatus.ENDING.value, 0),
            "couriers_off": shift_counts.get(ShiftStatus.OFF.value, 0),
            "pending_moderation": pending,
            "problematic_orders": len(problematic),
            "avg_delivery_minutes": avg,
            "updated_at": now,
        }

    async def _orders_counts_by_status(self) -> list[tuple[OrderStatus, int]]:
        """Заказы по статусам, не тестовые — одним GROUP BY.

        Прямой запрос здесь, а не в OrderRepository: агрегат дашборда —
        предметная забота admin; правило то же, что у CourierRepository
        («репозиторий ходит в схему core», JOIN-ы между таблицами — норма).
        """
        res = await self.session.execute(
            select(Order.status, func.count())
            .where(Order.is_test.is_(False))
            .group_by(Order.status)
        )
        return [(status, int(cnt)) for status, cnt in res.all()]

    # ------------------------------------------------------------------
    # Поиск и история (задача 13) — чтение, без мутаций
    # ------------------------------------------------------------------

    async def search_orders(
        self,
        q: str | None,
        *,
        status: OrderStatus | None,
        page: int,
        page_size: int,
    ) -> tuple[list[Order], int]:
        """Поиск по номеру/телефону/адресу — см. OrderRepository.search."""
        return await self.orders.search(
            q, status=status, page=page, page_size=page_size
        )

    async def order_history(self, order_id: int) -> tuple[Order, list[StatusHistory]]:
        """Заказ + журнал переходов для карточки админа (AntD Timeline).

        404, если заказа нет, — существование не раскрываем никому.
        """
        order = await self.orders.get_by_id(order_id)
        if order is None:
            raise AdminNotFoundError("Order not found")
        history = await self.orders.list_history(order_id)
        return order, history

    async def order_route(
        self, order_id: int, routing: DispatchRouting
    ) -> OrderRouteResponse:
        """Маршрут курьера заказа из dispatch — для карты в admin-web.

        Заказ ищется в core (404, если его нет), затем у dispatch
        запрашивается маршрут курьера (GET /internal/routing/{courier_id}).
        404 также, если курьер не назначен или dispatch ещё не строил
        маршрут (у ручки dispatch на это 404). Недоступность dispatch —
        RoutingUnavailableError из клиента (API отдаёт 503).
        """
        order = await self.orders.get_by_id(order_id)
        if order is None:
            raise AdminNotFoundError("Order not found")
        if order.courier_id is None:
            raise AdminNotFoundError("Order has no assigned courier")

        route = await routing.get_route(order.courier_id)
        if route is None:
            raise AdminNotFoundError("Order route not built yet")

        return OrderRouteResponse(order_id=order.id, **route.model_dump())
