from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from common.enums import OrderStatus

from app.modules.routing.planner import (
    STOP_SERVICE_MINUTES,
    estimate_arrivals,
    plan_stops,
    should_publish_eta,
    summarize_route_metrics,
)
from app.modules.routing.schemas import RoutePoint


def make_order(
    order_id: int = 1,
    status: OrderStatus = OrderStatus.ASSIGNED,
    expected_at: datetime | None = None,
):
    return SimpleNamespace(
        order_id=order_id,
        status=status,
        client_id=5,
        expected_at=expected_at,
        pickup=SimpleNamespace(text="Забор", lat=59.93, lon=30.33),
        dropoff=SimpleNamespace(text="Доставка", lat=59.94, lon=30.34),
    )


def make_point(order_id: int, stop_type: str, lat: float, lon: float) -> RoutePoint:
    return RoutePoint(
        order_id=order_id,
        stop_type=stop_type,
        address_text="тест",
        lat=lat,
        lon=lon,
        seq=1,
    )


def test_plan_stops_assigned_has_pickup_before_dropoff():
    stops = plan_stops([make_order()], RoutePoint)

    assert [stop.stop_type for stop in stops] == ["pickup", "dropoff"]
    assert [stop.seq for stop in stops] == [1, 2]


def test_plan_stops_picked_up_has_only_dropoff():
    stops = plan_stops(
        [make_order(status=OrderStatus.PICKED_UP)],
        RoutePoint,
    )

    assert [stop.stop_type for stop in stops] == ["dropoff"]


def test_estimate_arrivals_empty_returns_dict():
    assert estimate_arrivals(59.93, 30.33, [], datetime.now(timezone.utc)) == {}


def test_estimate_arrivals_uses_router_legs_and_service_time():
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    stops = [
        make_point(1, "pickup", 59.93, 30.33),
        make_point(1, "dropoff", 59.94, 30.34),
    ]

    arrivals = estimate_arrivals(
        now=now,
        start_lat=59.92,
        start_lon=30.32,
        stops=stops,
        leg_durations_seconds=[600.0, 600.0],
    )

    # 10 минут в пути + 3 минуты обслуживания на заборе.
    assert arrivals[1] == now + timedelta(seconds=1200 + STOP_SERVICE_MINUTES * 60)


def test_estimate_arrivals_fallback_without_legs():
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    stops = [
        make_point(1, "pickup", 59.93, 30.33),
        make_point(1, "dropoff", 59.94, 30.34),
    ]

    arrivals = estimate_arrivals(
        now=now,
        start_lat=59.92,
        start_lon=30.32,
        stops=stops,
    )

    assert arrivals[1] > now
    assert arrivals[1] < now + timedelta(hours=1)


def test_summarize_route_metrics_adds_service_time_to_osrm_totals():
    stops = [
        make_point(1, "pickup", 59.93, 30.33),
        make_point(1, "dropoff", 59.94, 30.34),
    ]

    distance_km, duration_min = summarize_route_metrics(
        59.92,
        30.32,
        stops,
        total_distance_meters=5000,
        total_duration_seconds=900,
    )

    assert distance_km == 5.0
    assert duration_min == 15 + STOP_SERVICE_MINUTES


def test_should_publish_eta_only_above_threshold():
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)

    assert should_publish_eta(None, now) is True
    assert should_publish_eta(now, now + timedelta(minutes=10)) is False
    assert should_publish_eta(now, now + timedelta(minutes=10, seconds=1)) is True
    assert should_publish_eta(now, now - timedelta(minutes=11)) is True
