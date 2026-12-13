from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Route, Stop
from app.modules.routing.client import GeoPoint, get_geocoder_client
from app.modules.routing.ordering import nearest_neighbor_route
from app.modules.routing.osrm_client import OsrmClient
from app.modules.routing.planner import summarize_route_metrics
from app.modules.routing.repository import (
    delete_route as repo_delete_route,
    get_route,
    save_route as repo_save_route,
)
from app.modules.routing.schemas import (
    LineStringGeometry,
    RouteBuildRequest,
    RoutePoint,
    RouteResponse,
)

DUPLICATE_POINT_EPSILON = 1e-7


def _dedupe_waypoints(
    waypoints: list[tuple[float, float]],
) -> tuple[list[tuple[float, float]], list[int]]:
    unique: list[tuple[float, float]] = []
    index_map: list[int] = []
    for lat, lon in waypoints:
        if (
            unique
            and abs(unique[-1][0] - lat) <= DUPLICATE_POINT_EPSILON
            and abs(unique[-1][1] - lon) <= DUPLICATE_POINT_EPSILON
        ):
            index_map.append(len(unique) - 1)
            continue
        unique.append((lat, lon))
        index_map.append(len(unique) - 1)
    return unique, index_map


def _expand_leg_durations(
    leg_durations: list[float],
    index_map: list[int],
) -> list[float]:
    expanded: list[float] = []
    for idx in range(1, len(index_map)):
        if index_map[idx] == index_map[idx - 1]:
            expanded.append(0.0)
        else:
            expanded.append(leg_durations[index_map[idx] - 1])
    return expanded


async def geocode_address(address: str) -> GeoPoint:
    client = await get_geocoder_client()
    return await client.geocode(address)


async def build_route(
    request: RouteBuildRequest,
    osrm: OsrmClient | None = None,
) -> RouteResponse:
    degraded = any(point.degraded for point in request.points)

    ordered_points, _ = nearest_neighbor_route(
        request.courier_lat,
        request.courier_lon,
        request.points,
    )

    waypoints = [(request.courier_lat, request.courier_lon)]
    waypoints.extend((point.lat, point.lon) for point in ordered_points)
    osrm_points, index_map = _dedupe_waypoints(waypoints)

    route_data = await (osrm or OsrmClient()).get_route(osrm_points)
    leg_durations: list[float] | None = None

    if (
        route_data is not None
        and len(route_data.leg_durations_seconds) == len(osrm_points) - 1
    ):
        distance_km, duration_min = summarize_route_metrics(
            request.courier_lat,
            request.courier_lon,
            ordered_points,
            total_distance_meters=route_data.total_distance_meters,
            total_duration_seconds=route_data.total_duration_seconds,
        )
        leg_durations = _expand_leg_durations(
            route_data.leg_durations_seconds,
            index_map,
        )
        # Если OSRM вернул маршрут, но пустую геометрию — рисуем прямые
        # отрезки, чтобы приложение не осталось без линии.
        geometry = LineStringGeometry.from_latlon(route_data.geometry or osrm_points)
    else:
        # OSRM недоступен/не настроен или ответил неполно: считаем по прямой
        # с коэффициентом обхода. Это и есть degraded-режим M8.
        degraded = True
        distance_km, duration_min = summarize_route_metrics(
            request.courier_lat,
            request.courier_lon,
            ordered_points,
        )
        # Даже без OSRM отдаём геометрию — прямые отрезки между точками.
        # Приложение сможет показать направление, а degraded=true скажет,
        # что линия не дорожная.
        geometry = LineStringGeometry.from_latlon(waypoints)

    return RouteResponse(
        courier_id=request.courier_id,
        distance_km=distance_km,
        duration_min=duration_min,
        degraded=degraded,
        stops=ordered_points,
        geometry=geometry,
        built_at=datetime.now(timezone.utc).isoformat(),
        leg_durations_seconds=leg_durations,
    )


async def save_route(
    request: RouteBuildRequest,
    session: AsyncSession,
    osrm: OsrmClient | None = None,
) -> RouteResponse:
    route_resp = await build_route(request, osrm=osrm)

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
        geometry=route_resp.geometry.model_dump(mode="json") if route_resp.geometry else None,
        built_at=datetime.now(timezone.utc),
        stops=stops,
    )
    await repo_save_route(route_obj, session)
    await session.commit()

    return route_resp


async def clear_route(courier_id: int, session: AsyncSession) -> bool:
    deleted = await repo_delete_route(courier_id, session)
    await session.commit()
    return deleted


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
        geometry=(
            LineStringGeometry.model_validate(route.geometry)
            if route.geometry
            else None
        ),
        built_at=(
            route.built_at.isoformat()
            if route.built_at
            else ""
        ),
    )
