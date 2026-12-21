"""Маршрут курьера по заказу для участников (клиент, курьер, админ).

API-тесты не ходят в сеть: get_routing подменяется FakeRouting, как в
tests/admin/test_route.py. Проверяем права участников и контракт
GET /v1/orders/{order_id}/route.
"""
from __future__ import annotations

import pytest

from app.modules.admin.routing import RoutingUnavailableError, get_routing
from app.modules.admin.schemas import CourierRoute
from tests.orders.conftest import (
    bearer,
    register,
    seed_courier_profile,
    seed_order,
    user_id_of,
)

ROUTE_PAYLOAD = {
    "courier_id": None,  # подставляется в фикстуре — id профиля
    "distance_km": 12.5,
    "duration_min": 35,
    "degraded": False,
    "stops": [
        {
            "order_id": 1,
            "stop_type": "pickup",
            "address_text": "Лиговский пр., д. 50",
            "lat": 59.92,
            "lon": 30.36,
            "seq": 1,
            "degraded": False,
        },
        {
            "order_id": 1,
            "stop_type": "dropoff",
            "address_text": "Невский пр., д. 28",
            "lat": 59.9355,
            "lon": 30.3257,
            "seq": 2,
            "degraded": False,
        },
    ],
    "geometry": {
        "type": "LineString",
        # GeoJSON: [lon, lat]
        "coordinates": [[30.36, 59.92], [30.34, 59.93], [30.3257, 59.9355]],
    },
    "built_at": "2026-12-07T12:00:00+00:00",
}


class FakeRouting:
    def __init__(self, route: CourierRoute | None = None, error: Exception | None = None):
        self.route = route
        self.error = error
        self.requested: list[int] = []

    async def get_route(self, courier_id: int) -> CourierRoute | None:
        self.requested.append(courier_id)
        if self.error is not None:
            raise self.error
        return self.route


@pytest.fixture()
def routing(client):
    fake = FakeRouting()
    client.app.dependency_overrides[get_routing] = lambda: fake
    yield fake
    client.app.dependency_overrides.pop(get_routing, None)


@pytest.fixture()
def route_env(client):
    """Клиент-владелец, назначенный курьер, другой курьер, админ и заказ."""
    maria = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    ivan = register(client, "Иван", "ivan@example.com", "+79117770003", "courier")
    petr = register(client, "Пётр", "petr@example.com", "+79117770004", "courier")
    admin = register(client, "Админ", "admin@example.com", "+79117770002", "admin")
    ivan_profile = seed_courier_profile(user_id_of(ivan["access_token"]))
    petr_profile = seed_courier_profile(user_id_of(petr["access_token"]))
    order = seed_order(
        client_id=user_id_of(maria["access_token"]),
        status="in_transit",
        courier_id=ivan_profile,
    )
    return {
        "maria": maria,
        "ivan": ivan,
        "petr": petr,
        "admin": admin,
        "ivan_profile": ivan_profile,
        "petr_profile": petr_profile,
        "order": order,
    }


def _route_for(profile: int) -> CourierRoute:
    return CourierRoute.model_validate({**ROUTE_PAYLOAD, "courier_id": profile})


class TestOrderRouteEndpoint:
    def test_owner_client_gets_route(self, client, route_env, routing):
        routing.route = _route_for(route_env["ivan_profile"])

        r = client.get(
            f"/v1/orders/{route_env['order']}/route",
            headers=bearer(route_env["maria"]["access_token"]),
        )

        assert r.status_code == 200, r.text
        data = r.json()
        assert data["order_id"] == route_env["order"]
        assert data["courier_id"] == route_env["ivan_profile"]
        assert data["distance_km"] == 12.5
        assert data["duration_min"] == 35
        assert data["degraded"] is False
        assert data["built_at"] == "2026-12-07T12:00:00+00:00"
        assert len(data["stops"]) == 2
        assert data["geometry"]["type"] == "LineString"
        assert data["geometry"]["coordinates"][0] == [30.36, 59.92]
        assert routing.requested == [route_env["ivan_profile"]]

    def test_assigned_courier_gets_route(self, client, route_env, routing):
        routing.route = _route_for(route_env["ivan_profile"])

        r = client.get(
            f"/v1/orders/{route_env['order']}/route",
            headers=bearer(route_env["ivan"]["access_token"]),
        )

        assert r.status_code == 200, r.text
        assert r.json()["order_id"] == route_env["order"]

    def test_admin_gets_route(self, client, route_env, routing):
        routing.route = _route_for(route_env["ivan_profile"])

        r = client.get(
            f"/v1/orders/{route_env['order']}/route",
            headers=bearer(route_env["admin"]["access_token"]),
        )

        assert r.status_code == 200, r.text

    def test_foreign_client_404(self, client, route_env, routing):
        other = register(client, "Ольга", "olga@example.com", "+79117770005", "client")

        r = client.get(
            f"/v1/orders/{route_env['order']}/route",
            headers=bearer(other["access_token"]),
        )

        assert r.status_code == 404
        assert routing.requested == []

    def test_foreign_courier_404(self, client, route_env, routing):
        r = client.get(
            f"/v1/orders/{route_env['order']}/route",
            headers=bearer(route_env["petr"]["access_token"]),
        )

        assert r.status_code == 404
        assert routing.requested == []

    def test_unauthorized_401(self, client, route_env, routing):
        r = client.get(f"/v1/orders/{route_env['order']}/route")
        assert r.status_code == 401

    def test_order_without_courier_404(self, client, route_env, routing):
        order = seed_order(
            client_id=user_id_of(route_env["maria"]["access_token"]),
            status="created",
            courier_id=None,
        )

        r = client.get(
            f"/v1/orders/{order}/route",
            headers=bearer(route_env["maria"]["access_token"]),
        )

        assert r.status_code == 404
        assert "courier" in r.json()["detail"].lower()
        assert routing.requested == []

    def test_route_not_built_yet_404(self, client, route_env, routing):
        routing.route = None

        r = client.get(
            f"/v1/orders/{route_env['order']}/route",
            headers=bearer(route_env["maria"]["access_token"]),
        )

        assert r.status_code == 404
        assert "route" in r.json()["detail"].lower()

    def test_dispatch_unavailable_503(self, client, route_env, routing):
        routing.error = RoutingUnavailableError("boom")

        r = client.get(
            f"/v1/orders/{route_env['order']}/route",
            headers=bearer(route_env["maria"]["access_token"]),
        )

        assert r.status_code == 503
        assert "unavailable" in r.json()["detail"].lower()
