from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Any

from common.enums import OrderStatus
from common.geo import fallback_eta_minutes, haversine_km

STOP_SERVICE_MINUTES = 3
ETA_THRESHOLD = timedelta(minutes=10)


def plan_stops(
    orders: Sequence[Any],
    make_point: Callable[..., Any],
    degraded: bool = False,
) -> list[Any]:
    points: list[Any] = []
    seq = 0
    for order in orders:
        status = order.status
        if status == OrderStatus.ASSIGNED:
            seq += 1
            points.append(
                make_point(
                    lat=order.pickup.lat,
                    lon=order.pickup.lon,
                    address_text=order.pickup.text,
                    stop_type="pickup",
                    order_id=order.order_id,
                    seq=seq,
                    degraded=degraded,
                )
            )
        if status in (OrderStatus.ASSIGNED, OrderStatus.PICKED_UP, OrderStatus.IN_TRANSIT):
            seq += 1
            points.append(
                make_point(
                    lat=order.dropoff.lat,
                    lon=order.dropoff.lon,
                    address_text=order.dropoff.text,
                    stop_type="dropoff",
                    order_id=order.order_id,
                    seq=seq,
                    degraded=degraded,
                )
            )
    return points


def estimate_arrivals(
    start_lat: float,
    start_lon: float,
    stops: Sequence[Any],
    now: datetime,
    service_minutes: int = STOP_SERVICE_MINUTES,
    leg_durations_seconds: Sequence[float] | None = None,
) -> dict[int, datetime]:
    if not stops:
        return {}

    use_router = (
        leg_durations_seconds is not None
        and len(leg_durations_seconds) == len(stops)
    )

    arrivals: dict[int, datetime] = {}
    lat, lon = start_lat, start_lon
    km = 0.0
    travel_seconds = 0.0
    stops_done = 0

    for idx, stop in enumerate(stops):
        if use_router:
            travel_seconds += leg_durations_seconds[idx]  # type: ignore[index]
            total_seconds = travel_seconds + stops_done * service_minutes * 60
        else:
            km += haversine_km(lat, lon, stop.lat, stop.lon)
            lat, lon = stop.lat, stop.lon
            total_seconds = (
                fallback_eta_minutes(km) + stops_done * service_minutes
            ) * 60

        if stop.stop_type == "dropoff":
            arrivals[stop.order_id] = now + timedelta(seconds=total_seconds)

        stops_done += 1

    return arrivals


def summarize_route_metrics(
    start_lat: float,
    start_lon: float,
    stops: Sequence[Any],
    service_minutes: int = STOP_SERVICE_MINUTES,
    total_distance_meters: float | None = None,
    total_duration_seconds: float | None = None,
) -> tuple[float, int]:
    if not stops:
        return 0.0, 0

    extra_service_min = max(0, len(stops) - 1) * service_minutes
    if total_distance_meters is not None and total_duration_seconds is not None:
        distance_km = round(total_distance_meters / 1000.0, 2)
        duration_min = round(total_duration_seconds / 60.0) + extra_service_min
        return distance_km, duration_min

    lat, lon = start_lat, start_lon
    km = 0.0
    for stop in stops:
        km += haversine_km(lat, lon, stop.lat, stop.lon)
        lat, lon = stop.lat, stop.lon

    return round(km, 2), fallback_eta_minutes(km) + extra_service_min


def should_publish_eta(
    previous: datetime | None,
    new: datetime,
    threshold: timedelta = ETA_THRESHOLD,
) -> bool:
    if previous is None:
        return True
    return abs(new - previous) > threshold
