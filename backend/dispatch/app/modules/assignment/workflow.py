from __future__ import annotations

import dataclasses
import logging
import time
from collections import Counter
from collections.abc import Callable, Collection
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from common.enums import OrderStatus, ShiftStatus
from common.event_models import OrderSnapshot

from .gateways import AssignResult, CoreGateway, GatewayUnavailable, TrackingGateway

log = logging.getLogger(__name__)


class Outcome(StrEnum):
    ASSIGNED = "assigned"
    NO_COURIER = "no_courier"   # подходящих курьеров нет: заказ остаётся в очереди
    NO_DATA = "no_data"         # core или tracking недоступны: решение не принято, повторит обход
    SKIPPED = "skipped"         # тестовый, с отключённым автоназначением или уже не «Создан»
    CONFLICT = "conflict"       # core вернул 409: заказ уже кому-то назначен, не повторяем
    REJECTED = "rejected"


class AssignmentWorkflow:
    REFUSAL_MEMORY_SECONDS = 600  # столько минут отказавшемуся курьеру тот же заказ не предлагаем

    def __init__(
        self,
        core: CoreGateway,
        tracking: TrackingGateway,
        *,
        select: Callable[..., tuple[int | None, float | None, bool]] | None = None,
        candidate_factory: Callable[..., Any] | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        monotonic: Callable[[], float] = time.monotonic,
        max_coord_age_minutes: int = 5,
    ) -> None:
        if select is None:
            from app.modules.assignment.service import select_courier as select
        if candidate_factory is None:
            from app.modules.assignment.schemas import CourierCandidate as candidate_factory
        self.core = core
        self.tracking = tracking
        self._select = select
        self._factory = candidate_factory
        self._clock = clock
        self._monotonic = monotonic
        self._max_age = max_coord_age_minutes
        self._refused: dict[int, dict[int, float]] = {}  # order_id -> {courier_id: до какого момента}

    def remember_refusal(self, order_id: int, courier_id: int) -> None:
        self._refused.setdefault(order_id, {})[courier_id] = self._monotonic() + self.REFUSAL_MEMORY_SECONDS

    def _banned(self, order_id: int) -> set[int]:
        now = self._monotonic()
        entry = self._refused.get(order_id, {})
        for courier_id in [c for c, until in entry.items() if until <= now]:
            del entry[courier_id]
        if not entry:
            self._refused.pop(order_id, None)
        return set(entry)

    async def _collect_candidates(self) -> list[Any]:
        # Кандидаты — только free/busy (репорт Макара): ending («заканчивает
        # смену», довозит последние заказы) и off (не на смене) новых
        # заказов не получают. Прежний фильтр «не off» после появления
        # ending назначал бы и «заканчивающего» — именно этого баг-репорт
        # и требовал избежать. Ядро тоже фильтрует (/available и валидация
        # assign), здесь — своя линия защиты на случай рассинхрона.
        couriers = [
            c for c in await self.core.available_couriers()
            if c.shift_status in (ShiftStatus.FREE, ShiftStatus.BUSY)
        ]
        positions = await self.tracking.positions([c.courier_id for c in couriers])
        return [
            self._factory(
                courier_id=c.courier_id,
                lat=positions[c.courier_id].lat,
                lon=positions[c.courier_id].lon,
                last_position_at=positions[c.courier_id].recorded_at,
                is_on_shift=True,
                active_orders=c.active_orders,
                max_active_orders=c.max_active_orders,
            )
            for c in couriers
            if c.courier_id in positions  # без положения курьера выбрать нельзя
        ]

    @staticmethod
    def _bump(candidates: list[Any], courier_id: int) -> list[Any]:
        out = []
        for c in candidates:
            if c.courier_id == courier_id:
                if hasattr(c, "model_copy"):
                    c = c.model_copy(update={"active_orders": c.active_orders + 1})
                else:
                    c = dataclasses.replace(c, active_orders=c.active_orders + 1)
            out.append(c)
        return out

    @staticmethod
    def _skippable(order: OrderSnapshot) -> bool:
        return order.is_test or order.auto_assign_disabled or order.status != OrderStatus.CREATED

    async def _decide_and_assign(
        self, order: OrderSnapshot, candidates: list[Any], exclude: Collection[int]
    ) -> tuple[Outcome, int | None]:
        banned = self._banned(order.order_id) | set(exclude)
        pool = [c for c in candidates if c.courier_id not in banned]
        courier_id, distance_km, _ = self._select(
            candidates=pool,
            pickup_lat=order.pickup.lat,
            pickup_lon=order.pickup.lon,
            is_test=order.is_test,
            auto_assign_disabled=order.auto_assign_disabled,
            now=self._clock(),
            max_coord_age_minutes=self._max_age,
        )
        if courier_id is None:
            log.info("assignment order=%s outcome=no_courier candidates=%d banned=%d", order.order_id, len(pool), len(banned))
            return Outcome.NO_COURIER, None

        result = await self.core.assign(order.order_id, courier_id)  # GatewayUnavailable уходит наверх (ретраи consumer)
        if result is AssignResult.OK:
            log.info("assignment order=%s outcome=assigned courier=%s distance_km=%s", order.order_id, courier_id, distance_km)
            return Outcome.ASSIGNED, courier_id
        if result is AssignResult.CONFLICT:
            log.info("assignment order=%s outcome=conflict courier=%s (409, не повторяем)", order.order_id, courier_id)
            return Outcome.CONFLICT, None
        log.warning("assignment order=%s outcome=%s courier=%s", order.order_id, result.value, courier_id)
        return (Outcome.SKIPPED if result is AssignResult.NOT_FOUND else Outcome.REJECTED), None

    async def try_assign(self, order: OrderSnapshot, exclude: Collection[int] = ()) -> Outcome:
        if self._skippable(order):
            log.info("assignment order=%s outcome=skipped (is_test=%s auto_assign_disabled=%s status=%s)",
                     order.order_id, order.is_test, order.auto_assign_disabled, order.status)
            return Outcome.SKIPPED
        try:
            candidates = await self._collect_candidates()
        except GatewayUnavailable as exc:
            log.warning("assignment order=%s outcome=no_data: %s", order.order_id, exc)
            return Outcome.NO_DATA
        outcome, _ = await self._decide_and_assign(order, candidates, exclude)
        return outcome

    async def process_queue(self, limit: int = 50) -> dict[str, int]:
        stats: Counter[str] = Counter()
        try:
            orders = await self.core.pending_orders(limit)
            if not orders:
                return {}
            candidates = await self._collect_candidates()
        except GatewayUnavailable as exc:
            log.warning("queue sweep: no_data: %s", exc)
            return {Outcome.NO_DATA.value: 1}

        for order in orders:
            if self._skippable(order):
                stats[Outcome.SKIPPED.value] += 1
                continue
            try:
                outcome, courier_id = await self._decide_and_assign(order, candidates, ())
            except GatewayUnavailable as exc:
                log.warning("queue sweep interrupted: %s", exc)
                stats[Outcome.NO_DATA.value] += 1
                break  # остальные заказы дождутся следующего обхода
            stats[outcome.value] += 1
            if outcome is Outcome.ASSIGNED and courier_id is not None:
                candidates = self._bump(candidates, courier_id)
        log.info("queue sweep done: %s", dict(stats))
        return dict(stats)
