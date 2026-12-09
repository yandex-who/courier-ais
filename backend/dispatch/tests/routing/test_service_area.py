"""Проверка зоны обслуживания при построении маршрута."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.modules.routing.schemas import RouteBuildRequest, RoutePoint


def make_point(order_id: int = 1, stop_type: str = "pickup", lat: float = 59.93, lon: float = 30.33) -> RoutePoint:
    return RoutePoint(
        order_id=order_id,
        stop_type=stop_type,
        address_text="тестовый адрес",
        lat=lat,
        lon=lon,
        seq=1,
    )


def test_route_inside_service_area_is_accepted():
    request = RouteBuildRequest(
        courier_id=12,
        courier_lat=59.93,
        courier_lon=30.34,
        points=[make_point()],
    )

    assert request.courier_id == 12


def test_courier_outside_service_area_is_rejected():
    with pytest.raises(ValidationError):
        RouteBuildRequest(
            courier_id=12,
            courier_lat=45.3924,
            courier_lon=-73.9578,  # Монреаль
            points=[make_point()],
        )


def test_point_outside_service_area_is_rejected():
    with pytest.raises(ValidationError):
        RouteBuildRequest(
            courier_id=12,
            courier_lat=59.93,
            courier_lon=30.34,
            points=[make_point(lat=45.3924, lon=-73.9578)],
        )


def test_route_point_can_be_read_outside_service_area():
    """Ответ GET не валидируется: сохранённый маршрут должен читаться."""
    point = make_point(lat=45.3924, lon=-73.9578)

    assert point.lat == 45.3924
    assert point.lon == -73.9578
