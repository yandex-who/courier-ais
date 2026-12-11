from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.modules.assignment.gateways import CoreCourier, CourierPosition
from app.modules.assignment.schemas import SelectCourierRequest
from app.modules.assignment.service import select_courier_for_order


NOW = datetime(2026, 12, 11, 20, 0, tzinfo=timezone.utc)


class FakeCore:
    def __init__(self, couriers: list[CoreCourier]) -> None:
        self.couriers = couriers

    async def available_couriers(self) -> list[CoreCourier]:
        return self.couriers


class FakeTracking:
    def __init__(self, positions: dict[int, CourierPosition]) -> None:
        self.data = positions

    async def positions(self, courier_ids: list[int]) -> dict[int, CourierPosition]:
        return {
            courier_id: self.data[courier_id]
            for courier_id in courier_ids
            if courier_id in self.data
        }


def make_courier(courier_id: int, shift_status: str = "free") -> CoreCourier:
    return CoreCourier(
        courier_id=courier_id,
        shift_status=shift_status,
        active_orders=0,
        max_active_orders=3,
    )


def make_position(courier_id: int, lat: float, lon: float) -> CourierPosition:
    return CourierPosition(
        courier_id=courier_id,
        lat=lat,
        lon=lon,
        recorded_at=NOW - timedelta(seconds=30),
    )


@pytest.mark.asyncio
async def test_select_endpoint_uses_core_and_tracking_data():
    core = FakeCore([make_courier(1), make_courier(2)])
    tracking = FakeTracking(
        {
            1: make_position(1, 59.9300, 30.3300),
            2: make_position(2, 59.9900, 30.5000),
        }
    )

    response = await select_courier_for_order(
        SelectCourierRequest(pickup_lat=59.9343, pickup_lon=30.3351),
        core=core,
        tracking=tracking,
        now=NOW,
    )

    assert response.courier_id == 1
    assert response.distance_km is not None
    assert response.distance_km < 1


@pytest.mark.asyncio
async def test_select_endpoint_skips_off_shift_and_couriers_without_position():
    core = FakeCore(
        [
            make_courier(1, shift_status="off"),
            make_courier(2),
            make_courier(3),
        ]
    )
    tracking = FakeTracking(
        {
            1: make_position(1, 59.9343, 30.3351),
            3: make_position(3, 59.9400, 30.3500),
        }
    )

    response = await select_courier_for_order(
        SelectCourierRequest(pickup_lat=59.9343, pickup_lon=30.3351),
        core=core,
        tracking=tracking,
        now=NOW,
    )

    # Курьер 1 не на смене, у курьера 2 нет позиции — остаётся только 3.
    assert response.courier_id == 3
