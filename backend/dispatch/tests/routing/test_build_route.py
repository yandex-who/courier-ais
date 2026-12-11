from __future__ import annotations

import pytest

from app.modules.routing.osrm_client import OsrmRouteData
from app.modules.routing.schemas import RouteBuildRequest, RoutePoint
from app.modules.routing.service import build_route


def make_point(order_id: int, stop_type: str, lat: float, lon: float) -> RoutePoint:
    return RoutePoint(
        order_id=order_id,
        stop_type=stop_type,
        address_text="тест",
        lat=lat,
        lon=lon,
        seq=1,
    )


class FakeOsrm:
    def __init__(self, data: OsrmRouteData | None) -> None:
        self.data = data
        self.calls: list[list[tuple[float, float]]] = []

    async def get_route(self, points):
        self.calls.append(list(points))
        return self.data


def make_request() -> RouteBuildRequest:
    return RouteBuildRequest(
        courier_id=12,
        courier_lat=59.92,
        courier_lon=30.32,
        points=[
            make_point(1, "dropoff", 59.94, 30.34),
            make_point(1, "pickup", 59.93, 30.33),
        ],
    )


@pytest.mark.asyncio
async def test_build_route_uses_osrm_totals_and_legs():
    osrm = FakeOsrm(
        OsrmRouteData(
            total_distance_meters=5000.0,
            total_duration_seconds=900.0,
            leg_durations_seconds=[300.0, 600.0],
            geometry=[(59.92, 30.32), (59.93, 30.33), (59.94, 30.34)],
        )
    )

    route = await build_route(make_request(), osrm=osrm)

    assert route.degraded is False
    assert route.distance_km == 5.0
    assert route.duration_min == 15 + 3
    assert route.leg_durations_seconds == [300.0, 600.0]
    assert [stop.stop_type for stop in route.stops] == ["pickup", "dropoff"]
    # Геометрия отдаётся в GeoJSON: [lon, lat].
    assert route.geometry is not None
    assert route.geometry.type == "LineString"
    assert route.geometry.coordinates[0] == (30.32, 59.92)
    assert len(route.geometry.coordinates) == 3
    # Первая точка запроса к OSRM — позиция курьера.
    assert osrm.calls[0][0] == (59.92, 30.32)


@pytest.mark.asyncio
async def test_build_route_dedupes_courier_on_pickup_point():
    request = RouteBuildRequest(
        courier_id=12,
        courier_lat=59.93,
        courier_lon=30.33,
        points=[
            make_point(1, "pickup", 59.93, 30.33),
            make_point(1, "dropoff", 59.94, 30.34),
        ],
    )
    osrm = FakeOsrm(
        OsrmRouteData(
            total_distance_meters=1500.0,
            total_duration_seconds=300.0,
            leg_durations_seconds=[300.0],
            geometry=[(59.93, 30.33), (59.94, 30.34)],
        )
    )

    route = await build_route(request, osrm=osrm)

    # Курьер уже на точке забора: одинаковые waypoints не отправляем,
    # иначе OSRM может нарисовать петлю вокруг квартала.
    assert osrm.calls[0] == [(59.93, 30.33), (59.94, 30.34)]
    # Длительность раскладывается обратно по остановкам: до забора 0 сек.
    assert route.leg_durations_seconds == [0.0, 300.0]
    assert route.degraded is False
    assert route.geometry is not None
    assert route.geometry.coordinates == [(30.33, 59.93), (30.34, 59.94)]


@pytest.mark.asyncio
async def test_build_route_falls_back_to_haversine_when_osrm_unavailable():
    osrm = FakeOsrm(None)

    route = await build_route(make_request(), osrm=osrm)

    assert route.degraded is True
    assert route.distance_km > 0
    assert route.duration_min >= 1
    assert route.leg_durations_seconds is None
    # Без OSRM всё равно отдаём линию: прямые отрезки курьер -> забор -> доставка.
    assert route.geometry is not None
    assert route.geometry.type == "LineString"
    assert route.geometry.coordinates == [
        (30.32, 59.92),
        (30.33, 59.93),
        (30.34, 59.94),
    ]


@pytest.mark.asyncio
async def test_build_route_falls_back_on_incomplete_osrm_legs():
    osrm = FakeOsrm(
        OsrmRouteData(
            total_distance_meters=5000.0,
            total_duration_seconds=900.0,
            leg_durations_seconds=[300.0],
            geometry=[],
        )
    )

    route = await build_route(make_request(), osrm=osrm)

    assert route.degraded is True
    assert route.leg_durations_seconds is None
    assert route.geometry is not None
    assert route.geometry.type == "LineString"
