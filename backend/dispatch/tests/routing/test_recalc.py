from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from common.enums import OrderStatus
from common.event_models import Address, OrderEtaChanged, OrderSnapshot

from app.modules.routing.recalc import RouteRecalculator
from app.modules.routing.schemas import RouteResponse


NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def make_order(status: OrderStatus = OrderStatus.ASSIGNED, expected_at: datetime | None = None) -> OrderSnapshot:
    return OrderSnapshot(
        order_id=1,
        status=status,
        source="client",
        client_id=5,
        pickup=Address(text="Забор", lat=59.93, lon=30.33),
        dropoff=Address(text="Доставка", lat=59.94, lon=30.34),
        recipient_phone="+79990001122",
        expected_at=expected_at,
        created_at=NOW,
    )


class FakeCore:
    def __init__(self, orders):
        self.orders = orders

    async def active_orders(self, courier_id: int):
        return self.orders


class FakeTracking:
    def __init__(self, position):
        self.position_value = position
        self.calls = 0

    async def position(self, courier_id: int):
        self.calls += 1
        return self.position_value


class FakePublisher:
    def __init__(self):
        self.events = []

    async def publish(self, envelope):
        self.events.append(envelope)


class FakeEtaMemory:
    def __init__(self):
        self.data: dict[int, datetime] = {}

    async def get(self, order_id: int):
        return self.data.get(order_id)

    async def set(self, order_id: int, eta: datetime):
        self.data[order_id] = eta


class FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None


def session_factory():
    return FakeSession()


def make_recalculator(core, tracking, publisher, memory, saved, cleared):
    async def fake_save(request, session):
        saved.append(request)
        legs = [600.0] * len(request.points)
        return RouteResponse(
            courier_id=request.courier_id,
            distance_km=1.0,
            duration_min=10,
            degraded=False,
            stops=request.points,
            built_at=NOW.isoformat(),
            leg_durations_seconds=legs,
        )

    async def fake_clear(courier_id, session):
        cleared.append(courier_id)
        return True

    return RouteRecalculator(
        core,
        tracking,
        session_factory,
        publisher,
        memory,
        save_route=fake_save,
        clear_route=fake_clear,
        clock=lambda: NOW,
    )


@pytest.mark.asyncio
async def test_first_eta_is_published_without_previous():
    publisher, memory, saved, cleared = FakePublisher(), FakeEtaMemory(), [], []
    recalc = make_recalculator(
        FakeCore([make_order()]),
        FakeTracking(SimpleNamespace(lat=59.92, lon=30.32)),
        publisher,
        memory,
        saved,
        cleared,
    )

    await recalc.recalculate(12)

    assert len(saved) == 1
    # Первый ETA тоже нужен клиенту: публикуем его с previous_eta=null.
    assert len(publisher.events) == 1
    event = publisher.events[0].parse()
    assert isinstance(event, OrderEtaChanged)
    assert event.order_id == 1
    assert event.previous_eta is None
    # 10 минут в пути + 3 минуты на заборе.
    expected = NOW + timedelta(seconds=1200 + 180)
    assert event.new_eta == expected
    assert memory.data[1] == expected


@pytest.mark.asyncio
async def test_first_eta_uses_expected_at_and_respects_threshold():
    publisher, memory, saved, cleared = FakePublisher(), FakeEtaMemory(), [], []
    recalc = make_recalculator(
        FakeCore([make_order(expected_at=NOW + timedelta(minutes=20))]),
        FakeTracking(SimpleNamespace(lat=59.92, lon=30.32)),
        publisher,
        memory,
        saved,
        cleared,
    )

    await recalc.recalculate(12)

    # Новый ETA — 23 минуты, разница с expected_at — 3 минуты, порог не превышен.
    assert publisher.events == []
    assert memory.data == {}


@pytest.mark.asyncio
async def test_eta_shift_above_threshold_publishes_event():
    publisher, memory, saved, cleared = FakePublisher(), FakeEtaMemory(), [], []
    memory.data[1] = NOW + timedelta(minutes=5)
    recalc = make_recalculator(
        FakeCore([make_order()]),
        FakeTracking(SimpleNamespace(lat=59.92, lon=30.32)),
        publisher,
        memory,
        saved,
        cleared,
    )

    await recalc.recalculate(12)

    assert len(publisher.events) == 1
    event = publisher.events[0].parse()
    assert isinstance(event, OrderEtaChanged)
    assert event.order_id == 1
    assert event.previous_eta == NOW + timedelta(minutes=5)
    assert event.new_eta == NOW + timedelta(seconds=1200 + 180)


@pytest.mark.asyncio
async def test_small_eta_shift_does_not_publish_event():
    publisher, memory, saved, cleared = FakePublisher(), FakeEtaMemory(), [], []
    memory.data[1] = NOW + timedelta(minutes=20)
    recalc = make_recalculator(
        FakeCore([make_order()]),
        FakeTracking(SimpleNamespace(lat=59.92, lon=30.32)),
        publisher,
        memory,
        saved,
        cleared,
    )

    await recalc.recalculate(12)

    assert publisher.events == []
    assert memory.data[1] == NOW + timedelta(minutes=20)


@pytest.mark.asyncio
async def test_no_active_orders_clears_route_and_skips_tracking():
    publisher, memory, saved, cleared = FakePublisher(), FakeEtaMemory(), [], []
    tracking = FakeTracking(SimpleNamespace(lat=59.92, lon=30.32))
    recalc = make_recalculator(FakeCore([]), tracking, publisher, memory, saved, cleared)

    await recalc.recalculate(12)

    assert cleared == [12]
    assert saved == []
    assert tracking.calls == 0


@pytest.mark.asyncio
async def test_missing_position_marks_points_degraded():
    publisher, memory, saved, cleared = FakePublisher(), FakeEtaMemory(), [], []
    recalc = make_recalculator(
        FakeCore([make_order()]),
        FakeTracking(None),
        publisher,
        memory,
        saved,
        cleared,
    )

    await recalc.recalculate(12)

    assert len(saved) == 1
    assert all(point.degraded for point in saved[0].points)
