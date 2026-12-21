"""
Слой логики модуля partners (M4 — задачи 14–15 плана): партнёрская
API-интеграция.

Данные берёт только через repository.py; мутации заказа (создание строк,
журналы, события) — свои, но по тем же инвариантам, что в OrderService:
заказ + история + order.created в outbox пишутся ОДНОЙ транзакцией
(задача 5: «откат не оставляет полузаписей»), отмена партнёром —
Initiator.PARTNER, партнёр видит только свои заказы.

Ключевые правила:
- X-API-Key: в БД хэш (sha256), ключ показывается один раз;
  заблокированный/отклонённый партнёр — 403 (задача 14);
- идемпотентность по (partner_id, external_id): повтор возвращает тот же
  заказ (200, не 201), дубля не создаёт; дубли внутри батча — построчно
  в failed;
- тестовый ключ (pk_test_*) → is_test=true: заказ не назначается
  курьерам и не попадает в отчёты (НЭ8);
- перевыпуск ключа атомарен (FOR UPDATE): новый ключ + новый секрет
  вебхука, старые умирают в той же транзакции;
- лимит запросов ≈100/мин проверяется в api-слое ДО бизнес-логики
  (задача 14): даже невалидный запрос не должен обходить лимит.

Адреса партнёрского заказа приходят по контракту Address из
common.event_models (lat/lon обязательны). Если партнёр прислал адреса
без координат (расширенный вход AddressInput в схеме запроса) —
координаты спрашивает геокодер dispatch, как при клиентском заказе;
адрес, который не удалось геокодировать, — 422 address_not_geocoded.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.exc import IntegrityError

from app.db.models import Order, OutboxEvent, Partner, StatusHistory
from app.modules.couriers.repository import CourierRepository
from app.modules.orders.geocoder import (
    DispatchGeocoder,
    GeocodeNotFoundError,
    GeocoderUnavailableError,
)
from app.modules.orders.repository import ACTIVE_CLIENT_STATUSES
from app.modules.orders.snapshot import build_order_snapshot
from app.modules.partners.repository import PartnerRepository
from app.modules.partners.schemas import (
    PartnerAddressInput,
    PartnerBatchCreateResponse,
    PartnerOrderCreateRequest,
    PartnerOrderResponse,
)
from app.modules.partners.security import (
    generate_api_key,
    generate_webhook_secret,
    hash_api_key,
    is_test_key,
)
from app.modules.orders.status_machine import TransitionError, transition
from common.enums import Initiator, OrderStatus
from common.event_models import (
    Address,
    EventEnvelope,
    OrderCreated,
    OrderStatusChanged,
)
from common.outbox import write_event

log = logging.getLogger(__name__)

# Строковые статусы партнёра (словарь значений — app/db/models.py).
_PARTNER_PENDING = "pending"
_PARTNER_ACTIVE = "active"
_PARTNER_BLOCKED = "blocked"
_PARTNER_REJECTED = "rejected"

# Статусы «активного» заказа партнёра — те же, что у клиента.
_ACTIVE_PARTNER_STATUSES = ACTIVE_CLIENT_STATUSES


class PartnerError(Exception):
    """Ошибка партнёрского запроса: код + HTTP-статус (мапится в api-слое)."""

    def __init__(self, code: str, message: str, http_status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


class PartnerNotFound(PartnerError):
    """Партнёр/заказ не найден (→ 404)."""

    def __init__(self, message: str = "Order not found") -> None:
        super().__init__("not_found", message, http_status=404)


class PartnerService:
    """Партнёры: регистрация, ключи, заказы, батчи, вебхук/склад."""

    def __init__(
        self,
        session,
        geocoder: DispatchGeocoder | None = None,
    ) -> None:
        self.session = session
        self.repo = PartnerRepository(session)
        self.geocoder = geocoder
        # Отмена назначенного заказа меняет число активных заказов курьера
        # (busy↔free) — пересчёт по лимиту, как в OrderService (задача 9).
        self.couriers = CourierRepository(session)

    # ------------------------------------------------------------------
    # Регистрация и ключи (задача 14: тестовый ключ, показ один раз)
    # ------------------------------------------------------------------

    async def register_partner(
        self, name: str, webhook_url: str | None
    ) -> tuple[Partner, str, str]:
        """Регистрация: заявка pending + ТЕСТОВЫЙ ключ + секрет вебхука.

        Возвращает (partner, raw_api_key, webhook_secret): ключ показывается
        один раз (в БД — только хэш), восстановление — только перевыпуск.
        Партнёр в pending создаёт тестовые заказы (is_test=true); рабочие
        (is_test=false) не даёт создавать 403 partner_pending — до approve
        админом (M5: «Approve партнёра = ключ Тестовый → Рабочий»).
        """
        if await self.repo.name_exists(name):
            raise PartnerError("name_exists", "Partner with this name already exists", 409)

        raw_key = generate_api_key(test=True)
        partner = Partner(
            name=name,
            status=_PARTNER_PENDING,
            api_key=hash_api_key(raw_key),
            webhook_url=webhook_url,
            webhook_secret=generate_webhook_secret(),
        )
        self.repo.add(partner)
        await self.session.commit()
        await self.session.refresh(partner)
        log.info(
            "partner registered: partner_id=%s name=%r (test key issued once)",
            partner.id, name,
        )
        return partner, raw_key, partner.webhook_secret

    async def reissue_key(self, partner: Partner) -> tuple[Partner, str, str]:
        """Перевыпуск ключа (задача 15): атомарно, старый ключ умирает.

        Строка блокируется FOR UPDATE (repo.get_by_id_for_update):
        параллельные перевыпуски не выдают два живых ключа. Новый ключ
        наследует тип по статусу: pending → pk_test, active → pk_live
        («Approve партнёра = ключ Тестовый → Рабочий», M5). Выдаётся и
        новый секрет вебхука — «вместе с ключом выдаётся секрет вебхука»
        (план, задача 15): старый считается скомпрометированным.
        """
        locked = await self.repo.get_by_id_for_update(partner.id)
        if locked is None:  # pragma: no cover — партнёр взят из заголовка
            raise PartnerNotFound("Partner not found")
        test = locked.status == _PARTNER_PENDING
        raw_key = generate_api_key(test=test)
        locked.api_key = hash_api_key(raw_key)
        locked.webhook_secret = generate_webhook_secret()
        await self.session.commit()
        await self.session.refresh(locked)
        log.info(
            "partner key reissued: partner_id=%s kind=%s (old key dead, shown once)",
            locked.id, "test" if test else "live",
        )
        return locked, raw_key, locked.webhook_secret

    # ------------------------------------------------------------------
    # Создание заказов (задача 14: идемпотентность по external_id)
    # ------------------------------------------------------------------

    async def create_order(
        self, partner: Partner, raw_key: str, req: PartnerOrderCreateRequest
    ) -> tuple[Order, bool]:
        """Создать заказ от партнёра. Возвращает (order, created).

        Идемпотентность: существует (partner_id, external_id) —
        (order, False), повтор не создаёт дубль (200, не 201).
        Транзакция ОДНА на заказ: строка + журнал + order.created
        в outbox — либо всё, либо ничего.

        is_test: True, если ключ тестовый (pk_test_*) ИЛИ партнёр
        пометил is_test в теле. Тестовый заказ не назначается курьерам
        и не попадает в отчёты (НЭ8).

        Отдельно про статусы партнёра: pending может создавать только
        тестовые заказы; rejected/blocked не создаёт ничего (403 —
        проверяется в api-слое по объекту партнёра, не здесь).
        """
        existing = await self.repo.get_order_by_external_id(
            partner.id, req.external_id
        )
        if existing is not None:
            return existing, False

        is_test = req.is_test or is_test_key(raw_key)
        if not is_test and partner.status == _PARTNER_PENDING:
            # pending-заявка создаёт только тестовые заказы: рабочий
            # (pk_live/is_test=false) — после approve админом (M5).
            raise PartnerError(
                "partner_pending",
                "Pending partner can create test orders only "
                "(use pk_test_ key or is_test=true)",
                http_status=403,
            )

        pickup, dropoff = await self._resolve_addresses(req)
        order = await self._insert_order(partner, req, pickup, dropoff, is_test)
        return order, True

    async def _resolve_addresses(
        self, req: PartnerOrderCreateRequest
    ) -> tuple[Address, Address]:
        """Адреса партнёра → Address с координатами (как у клиента).

        Координаты пришли — не трогаем; нет — геокодер dispatch.
        Ошибка геокодера — вверх (api мапит в 422/503): заказ не создаётся.
        """
        from app.modules.orders.geocoder import get_geocoder

        geocoder = self.geocoder if self.geocoder is not None else get_geocoder()

        async def one(addr: PartnerAddressInput) -> Address:
            if addr.lat is not None and addr.lon is not None:
                return Address(
                    text=addr.text, lat=addr.lat, lon=addr.lon, extra=addr.extra
                )
            lat, lon = await geocoder.geocode(addr.text)
            return Address(text=addr.text, lat=lat, lon=lon, extra=addr.extra)

        return await one(req.pickup), await one(req.dropoff)

    async def _insert_order(
        self,
        partner: Partner,
        req: PartnerOrderCreateRequest,
        pickup: Address,
        dropoff: Address,
        is_test: bool,
    ) -> Order:
        """INSERT заказа: строка + журнал + order.created — одной транзакцией.

        Гонка двух POST с одним external_id: оба прошли
        get_order_by_external_id без находки, уникальный индекс
        uq_orders_partner_external роняет второй INSERT (IntegrityError) —
        перечитываем существующий заказ и возвращаем его.

        Ревью PR: после rollback() ORM-объект partner истекает (expire_all
        внутри rollback), и обращение к partner.id лениво грузит строку —
        в async-сессии это MissingGreenlet → 500. Идемпотентный повтор
        «после проигранной гонки» обязан вернуть 200: id партнёра читаем
        в локальную переменную ДО транзакции.
        """
        partner_id = partner.id  # локально: partner истекает после rollback
        try:
            order = Order(
                partner_id=partner_id,
                external_id=req.external_id,
                status=OrderStatus.CREATED,
                pickup=pickup.model_dump(),
                dropoff=dropoff.model_dump(),
                parcel=req.parcel.model_dump(),
                recipient=req.recipient.model_dump(),
                comment=req.comment,
                is_test=is_test,
            )
            self.session.add(order)
            await self.session.flush()
            await self.session.refresh(order)

            self.session.add(
                StatusHistory(
                    order_id=order.id,
                    from_status=None,
                    to_status=OrderStatus.CREATED,
                    initiator=Initiator.PARTNER,
                    initiator_id=partner_id,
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
            await self.session.commit()
            return order
        except IntegrityError:
            await self.session.rollback()
            existing = await self.repo.get_order_by_external_id(
                partner_id, req.external_id
            )
            if existing is not None:
                return existing
            raise

    async def create_batch(
        self, partner: Partner, raw_key: str, orders: list[PartnerOrderCreateRequest]
    ) -> PartnerBatchCreateResponse:
        """Пакетное создание (задача 15): построчный результат.

        Частичный успех допустим: строка с ошибкой (дубль external_id
        в батче, негеокодированный адрес, pending-партнёр с рабочим
        запросом) не отменяет остальные. Каждая строка — своя транзакция:
        отказ строки не откатывает предыдущие успехи.
        """
        seen: set[str] = set()
        created: list[PartnerOrderResponse] = []
        failed: list[dict[str, Any]] = []

        for item in orders:
            if item.external_id in seen:
                failed.append(
                    {
                        "external_id": item.external_id,
                        "code": "duplicate_in_batch",
                        "reason": "external_id is duplicated within the batch",
                    }
                )
                continue
            seen.add(item.external_id)
            try:
                order, _ = await self.create_order(partner, raw_key, item)
            except GeocodeNotFoundError as e:
                # Тот же код, что в 422 одиночного создания: адрес не
                # геокодирован (found=false, degraded=true).
                failed.append(
                    {
                        "external_id": item.external_id,
                        "code": "address_not_geocoded",
                        "reason": str(e),
                    }
                )
                continue
            except (GeocoderUnavailableError, PartnerError) as e:
                failed.append(
                    {
                        "external_id": item.external_id,
                        "code": getattr(e, "code", "geocode_unavailable"),
                        "reason": str(e),
                    }
                )
                continue
            created.append(self._order_response(order))

        return PartnerBatchCreateResponse(
            created=created,
            failed=failed,
            total_created=len(created),
            total_failed=len(failed),
        )

    def _order_response(self, order: Order) -> PartnerOrderResponse:
        """Строка ответа о заказе партнёра (id, external_id, статус, is_test)."""
        return PartnerOrderResponse(
            id=order.id,
            external_id=order.external_id or "",
            status=order.status,
            is_test=order.is_test,
            created_at=order.created_at,
        )

    # ------------------------------------------------------------------
    # Статусы, списки, отмена
    # ------------------------------------------------------------------

    async def get_order_by_external_id(
        self, partner: Partner, external_id: str
    ) -> Order:
        """Заказ партнёра по external_id (только свой — иначе 404)."""
        order = await self.repo.get_order_by_external_id(partner.id, external_id)
        if order is None:
            raise PartnerNotFound(f"Order with external_id {external_id!r} not found")
        return order

    async def get_order_by_id(self, partner: Partner, order_id: int) -> Order:
        """Заказ партнёра по PK (только свой — иначе 404)."""
        order = await self.repo.get_order_by_id(partner.id, order_id)
        if order is None:
            raise PartnerNotFound(f"Order {order_id} not found")
        return order

    async def list_orders(
        self,
        partner: Partner,
        *,
        active_only: bool = False,
        history_only: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Order], int]:
        """Список заказов партнёра: активные / история / все (только свои)."""
        statuses: list[OrderStatus] | None = None
        if active_only:
            statuses = list(_ACTIVE_PARTNER_STATUSES)
        elif history_only:
            statuses = [s for s in OrderStatus if s not in _ACTIVE_PARTNER_STATUSES]
        return await self.repo.list_orders(
            partner.id, statuses=statuses, page=page, page_size=page_size
        )

    async def cancel_order(
        self, partner: Partner, order_id: int, reason: str
    ) -> Order:
        """Отмена заказа партнёром: только своего, до «Забран», с причиной.

        Ревью PR: отмена партнёром обязана делать то же, что клиентская
        (OrderService.cancel_order), иначе курьер не получает уведомление, а
        его смена «залипает» в busy:
        - переход — через статус-машину transition(old, CANCELLED,
          Initiator.PARTNER), а не скопированное руками правило
          «created/assigned → cancelled» (правило в одном месте);
        - courier_user_id — users.id назначенного курьера в снимке
          order.status_changed: notify создаёт курьеру уведомление
          «заказ отменён» (без него recipients=0);
        - пересчёт free/busy по лимиту той же транзакцией (задача 9):
          отмена assigned-заказа освобождает слот, busy → free.

        FOR UPDATE (как у клиента в OrderService): сценарий «dispatch
        назначает курьера одновременно с отменой» сериализуется на строке.
        Журнал (Initiator.PARTNER, reason) + событие — одной транзакцией;
        после «Забран» — 409 invalid_transition (статус-машина).
        """
        order = await self.repo.get_order_for_update(partner.id, order_id)
        if order is None:
            raise PartnerNotFound(f"Order {order_id} not found")

        old_status = order.status
        try:
            order.status = transition(old_status, OrderStatus.CANCELLED, Initiator.PARTNER)
        except TransitionError as e:
            raise PartnerError(
                "invalid_transition",
                f"Partner cannot cancel order in status {old_status.value!r} ({e})",
                http_status=409,
            ) from e

        # users.id назначенного курьера для notify (см. cancel_order
        # OrderService): при отмене из assigned курьер получает «отменён».
        courier_user_id = await self._courier_user_id(order.courier_id)

        self.session.add(
            StatusHistory(
                order_id=order.id,
                from_status=old_status,
                to_status=OrderStatus.CANCELLED,
                initiator=Initiator.PARTNER,
                initiator_id=partner.id,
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
                    new_status=OrderStatus.CANCELLED,
                    initiator=Initiator.PARTNER,
                    comment=reason,
                ),
                "core",
            ),
        )
        # Отмена освобождает слот лимита курьера: busy → free той же
        # транзакцией (задача 9) — партнёрская отмена не «залипает» busy.
        await self._recalc_courier_shift(
            order.courier_id, reason=f"partner order cancelled: {reason}"
        )
        await self.session.flush()
        await self.session.refresh(order)
        await self.session.commit()
        log.info(
            "partner order cancelled: order_id=%s partner_id=%s reason=%r",
            order.id, partner.id, reason,
        )
        return order

    async def _courier_user_id(self, courier_id: int | None) -> int | None:
        """users.id курьера по couriers.id — обратный маппинг для notify.

        Как OrderService._courier_user_id: профиль не найден → None —
        курьерские уведомления не создаются, ошибок нет.
        """
        if courier_id is None:
            return None
        profile = await self.couriers.get_profile_by_id(courier_id)
        return profile.user_id if profile else None

    async def _recalc_courier_shift(
        self, courier_id: int | None, *, reason: str
    ) -> None:
        """Пересчёт free/busy по лимиту активных заказов (задача 9).

        Копия логики OrderService._recalc_courier_shift (передавать
        OrderService целиком только ради этого метода — спаринг модулей
        хуже дублирования 20 строк; правило одно — resolve_shift_status).
        Вызывается в ТОЙ ЖЕ транзакции, что и отмена; событие
        courier.shift_changed — только при реальном изменении.

        После введения ending (репорт Макара) отмена здесь может закрыть
        курьеру смену: если курьер «заканчивает» и это был его последний
        активный заказ, resolve_shift_status вернёт off — событие уйдёт
        той же транзакцией, как и у отмены через orders.

        Профиль читается под FOR UPDATE: пересчёт сериализуется с другими
        мутациями заказов и shift/start|end (не оставляет ending с нулём
        заказов при конкурентной отмене).
        """
        from common.event_models import CourierShiftChanged
        from app.modules.couriers.shift_rules import resolve_shift_status

        if courier_id is None:
            return
        profile = await self.couriers.get_profile_by_id_for_update(courier_id)
        if profile is None:
            return
        # Мутация заказа ещё не в БД (autoflush=False) — flush до счётчика,
        # иначе пересчёт по данным до отмены.
        await self.session.flush()
        from app.modules.orders.repository import OrderRepository

        active_orders = await OrderRepository(self.session).count_active_by_courier(courier_id)
        target = resolve_shift_status(
            profile.shift_status, active_orders, profile.max_active_orders
        )
        if target == profile.shift_status:
            return  # без события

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

    # ------------------------------------------------------------------
    # Настройки партнёра (задача 15: вебхук и склад)
    # ------------------------------------------------------------------

    async def update_webhook(
        self, partner: Partner, webhook_url: str | None
    ) -> Partner:
        """Обновить URL вебхука (только https — валидация в схеме)."""
        partner.webhook_url = webhook_url
        await self.session.commit()
        await self.session.refresh(partner)
        return partner

    async def update_warehouse(
        self, partner: Partner, warehouse: dict
    ) -> Partner:
        """Обновить склад по умолчанию (Address → JSONB default_warehouse)."""
        partner.default_warehouse = warehouse
        await self.session.commit()
        await self.session.refresh(partner)
        return partner
