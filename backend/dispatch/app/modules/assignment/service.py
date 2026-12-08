from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from common.constants import MAX_CLOCK_SKEW_SECONDS
from common.geo import haversine_km

from app.modules.assignment.repository import get_available_couriers
from app.modules.assignment.schemas import (
    CourierCandidate,
    SelectCourierRequest,
    SelectCourierResponse,
)


MAX_COORD_AGE_MINUTES = 5


def select_courier(
    candidates: list[CourierCandidate],
    pickup_lat: float,
    pickup_lon: float,
    is_test: bool,
    auto_assign_disabled: bool,
    now: datetime,
    max_coord_age_minutes: int = MAX_COORD_AGE_MINUTES,
) -> tuple[int | None, float | None, bool]:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    if max_coord_age_minutes < 0:
        raise ValueError("max_coord_age_minutes cannot be negative")

    if is_test or auto_assign_disabled:
        return None, None, False

    max_age = timedelta(minutes=max_coord_age_minutes)

    available: list[CourierCandidate] = []

    for courier in candidates:
        if not courier.is_on_shift:
            continue

        if courier.active_orders >= courier.max_active_orders:
            continue

        if courier.last_position_at is None:
            continue

        position_time = courier.last_position_at

        if position_time.tzinfo is None or position_time.utcoffset() is None:
            continue

        position_age = now - position_time

        # Небольшой рассинхрон часов (позиция «из будущего») не должен
        # отбрасывать курьера: Tracking допускает тот же допуск.
        if (
            position_age > max_age
            or position_age < -timedelta(seconds=MAX_CLOCK_SKEW_SECONDS)
        ):
            continue

        available.append(courier)

    if not available:
        return None, None, False

    best_courier = min(
        available,
        key=lambda courier: (
            haversine_km(
                pickup_lat,
                pickup_lon,
                courier.lat,
                courier.lon,
            ),
            courier.active_orders,
        ),
    )

    distance = haversine_km(
        pickup_lat,
        pickup_lon,
        best_courier.lat,
        best_courier.lon,
    )

    return best_courier.courier_id, round(distance, 2), False


async def select_courier_for_order(
    request: SelectCourierRequest,
    session: AsyncSession,
) -> SelectCourierResponse:
    if request.is_test or request.auto_assign_disabled:
        return SelectCourierResponse(
            courier_id=None,
            distance_km=None,
            degraded=False,
        )

    candidates = await get_available_couriers(session)

    courier_id, distance_km, degraded = select_courier(
        candidates=candidates,
        pickup_lat=request.pickup_lat,
        pickup_lon=request.pickup_lon,
        is_test=request.is_test,
        auto_assign_disabled=request.auto_assign_disabled,
        now=datetime.now(timezone.utc),
    )

    return SelectCourierResponse(
        courier_id=courier_id,
        distance_km=distance_km,
        degraded=degraded,
    )
