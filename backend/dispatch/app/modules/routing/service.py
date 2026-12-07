from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Route, Stop
from app.modules.routing.repository import get_route, save_route as repo_save_route
from common.geo import haversine_km, fallback_eta_minutes

from app.modules.routing.client import GeoPoint, get_geocoder_client
from app.modules.routing.schemas import RouteBuildRequest, RoutePoint, RouteResponse


async def geocode_address(address: str) -> GeoPoint:
    client = await get_geocoder_client()
    return await client.geocode(address)


def _nearest_neighbor_route(
    courier_lat: float,
    courier_lon: float,
    points: list[RoutePoint],
) -> tuple[list[RoutePoint], float]:
    if not points:
        return [], 0.0

    remaining = points.copy()
    ordered = []
    picked_up_orders: set[int] = set()

    current_lat, current_lon = courier_lat, courier_lon
    total_km = 0.0

    while remaining:
        available_indices = [
            i
            for i, point in enumerate(remaining)
            if (
                point.stop_type == "pickup"
                or (
                    point.stop_type == "dropoff"
                    and point.order_id in picked_up_orders
                )
            )
        ]

        if not available_indices:
            raise ValueError(
                "Невозможно построить маршрут: "
                "для оставшихся точек отсутствуют доступные pickup"
            )

        nearest_idx = min(
            available_indices,
            key=lambda i: haversine_km(
                current_lat,
                current_lon,
                remaining[i].lat,
                remaining[i].lon,
            ),
        )

        nearest = remaining.pop(nearest_idx)

        dist = haversine_km(
            current_lat,
            current_lon,
            nearest.lat,
            nearest.lon,
        )

        total_km += dist
        ordered.append(nearest)

        # Запоминаем, что заказ уже забран
        if nearest.stop_type == "pickup":
            picked_up_orders.add(nearest.order_id)

        current_lat, current_lon = nearest.lat, nearest.lon

    for i, point in enumerate(ordered, 1):
        point.seq = i

    return ordered, total_km


async def build_route(request: RouteBuildRequest) -> RouteResponse:
    degraded = any(point.degraded for point in request.points)

    # Сортируем точки
    ordered_points, total_km = _nearest_neighbor_route(
        request.courier_lat,
        request.courier_lon,
        request.points,
    )

    # ETA по прямой с фактором обхода
    duration_min = fallback_eta_minutes(total_km)

    return RouteResponse(
        courier_id=request.courier_id,
        distance_km=round(total_km, 2),
        duration_min=duration_min,
        degraded=degraded,
        stops=ordered_points,
        built_at=datetime.now(timezone.utc).isoformat(),
    )


async def save_route(
    request: RouteBuildRequest,
    session: AsyncSession
) -> RouteResponse:
    route_resp = await build_route(request)

    stops = [
        Stop(
            order_id=pt.order_id,
            stop_type=pt.stop_type,
            seq=pt.seq,
            address_text=pt.address_text,
            lat=pt.lat,
            lon=pt.lon,
            planned_at=None,  # можно добавить ETA на каждую точку
        )
        for pt in route_resp.stops
    ]
    route_obj = Route(
        courier_id=request.courier_id,
        distance_km=route_resp.distance_km,
        duration_min=route_resp.duration_min,
        degraded=route_resp.degraded,
        built_at=datetime.now(timezone.utc),
        stops=stops,
    )
    await repo_save_route(route_obj, session)
    await session.commit()

    return route_resp

async def get_route_response(
    courier_id: int,
    session: AsyncSession,
) -> RouteResponse | None:

    route = await get_route(courier_id, session)

    if not route:
        return None

    stops = [
        RoutePoint(
            order_id=s.order_id,
            stop_type=s.stop_type,
            address_text=s.address_text,
            lat=s.lat,
            lon=s.lon,
            seq=s.seq,
        )
        for s in route.stops
    ]

    return RouteResponse(
        courier_id=route.courier_id,
        distance_km=route.distance_km,
        duration_min=route.duration_min,
        degraded=route.degraded,
        stops=stops,
        built_at=(
            route.built_at.isoformat()
            if route.built_at
            else ""
        ),
    )
