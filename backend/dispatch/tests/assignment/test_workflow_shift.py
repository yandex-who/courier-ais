"""Тесты фильтра кандидатов в AssignmentWorkflow (репорт Макара).

Кандидаты автоназначения — только курьеры в free/busy: ending
(«заканчивает смену» — довозит последние заказы) и off (не на смене)
новых заказов не получают. Прежний фильтр «shift_status != off» после
введения ending назначал бы и «заканчивающего» — курьер с непрерывным
потоком заказов не мог бы с него уйти.

Проверяем:
- _collect_candidates отбрасывает ending и off (даже если ядро по какой-то
  причине прислало их в /available — dispatch держит свою линию защиты);
- try_assign выбирает из оставшихся free/busy.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from common.enums import OrderStatus

from app.modules.assignment.gateways import (
    AssignResult,
    CoreCourier,
    CourierPosition,
    GatewayUnavailable,
)
from app.modules.assignment.workflow import AssignmentWorkflow, Outcome


class _FakeCore:
    """Шлюз core по контракту: список кандидатов + assign всегда OK."""

    def __init__(self, couriers: list[CoreCourier]) -> None:
        self.couriers = couriers
        self.assigned: list[tuple[int, int]] = []

    async def available_couriers(self) -> list[CoreCourier]:
        return list(self.couriers)

    async def pending_orders(self, limit: int = 50) -> list[dict]:
        return []

    async def assign(self, order_id: int, courier_id: int) -> AssignResult:
        self.assigned.append((order_id, courier_id))
        return AssignResult.OK


class _FakeTracking:
    """Шлюз tracking: свежая позиция у всех курьеров (фильтр смен не мешает)."""

    async def positions(self, courier_ids: list[int]) -> dict[int, CourierPosition]:
        now = datetime.now(timezone.utc)
        return {
            cid: CourierPosition(cid, 59.93, 30.33, now)
            for cid in courier_ids
        }


def _courier(cid: int, shift: str, active: int = 0, max_active: int = 3) -> CoreCourier:
    return CoreCourier(
        courier_id=cid, shift_status=shift,
        active_orders=active, max_active_orders=max_active,
    )


def _order(order_id: int = 1) -> Any:
    """OrderSnapshot для try_assign: обычный заказ, координаты СПб."""
    from common.event_models import Address, OrderSnapshot

    return OrderSnapshot(
        order_id=order_id,
        status=OrderStatus.CREATED,
        source="client",
        pickup=Address(text="pickup", lat=59.93, lon=30.33),
        dropoff=Address(text="dropoff", lat=59.94, lon=30.34),
        recipient_phone="+79110000000",
        is_test=False,
        auto_assign_disabled=False,
        created_at=datetime.now(timezone.utc),
    )


class TestCollectCandidatesShiftFilter:
    def test_ending_and_off_filtered_free_busy_kept(self):
        """free/busy остаются кандидатами, ending и off — нет (репорт
        Макара): именно это условие в workflow._collect_candidates."""
        core = _FakeCore([
            _courier(1, "free"),
            _courier(2, "busy", active=1),
            _courier(3, "ending", active=1),   # довозит — новых не даём
            _courier(4, "off"),
            _courier(5, "ending", active=0),   # даже без заказов (мгновенный off)
        ])
        wf = AssignmentWorkflow(core, _FakeTracking())

        candidates = asyncio.run(wf._collect_candidates())

        ids = [c.courier_id for c in candidates]
        assert ids == [1, 2]

    def test_try_assign_skips_ending_courier(self):
        """Единственный «кандидат» в ending → NO_COURIER: заказ остаётся
        в очереди, «заканчивающему» он не достанется."""
        core = _FakeCore([_courier(7, "ending", active=1)])
        wf = AssignmentWorkflow(core, _FakeTracking())

        outcome = asyncio.run(wf.try_assign(_order()))

        assert outcome is Outcome.NO_COURIER
        assert core.assigned == []

    def test_try_assign_picks_free_over_ending(self):
        """free-курьер и ending-курьер на одной точке: выберется free —
        фильтр проходит до выбора ближайшего."""
        core = _FakeCore([
            _courier(8, "ending", active=1),
            _courier(9, "free"),
        ])
        wf = AssignmentWorkflow(core, _FakeTracking())

        outcome = asyncio.run(wf.try_assign(_order(order_id=42)))

        assert outcome is Outcome.ASSIGNED
        assert core.assigned == [(42, 9)]
