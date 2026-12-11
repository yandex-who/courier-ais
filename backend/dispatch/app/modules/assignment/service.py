from datetime import datetime, timedelta, timezone

from common.constants import MAX_CLOCK_SKEW_SECONDS
from common.geo import haversine_km

from app.modules.assignment.schemas import CourierCandidate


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
