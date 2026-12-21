"""Маршрут заказа в админке: прокси dispatch + разбор контракта.

API-тесты не ходят в сеть: get_routing подменяется FakeRouting (как
get_positions в тестах «проблемных»). Клиент DispatchRouting проверяется
отдельно через httpx.MockTransport — без реального dispatch.
"""
from __future__ import annotations

import asyncio

import httpx
import pytest

from app.modules.admin.routing import (
    DispatchRouting,
    RoutingUnavailableError,
    get_routing,
)
from app.modules.admin.schemas import CourierRoute
from tests.admin.conftest import (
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
    """Заглушка клиента dispatch: route или исключение."""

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
    """Подмена get_routing на FakeRouting (по умолчанию маршрута нет)."""
    fake = FakeRouting()
    client.app.dependency_overrides[get_routing] = lambda: fake
    yield fake
    client.app.dependency_overrides.pop(get_routing, None)


@pytest.fixture()
def route_env(client):
    """Админ, клиент, курьер с профилем и заказ «В пути» у этого курьера."""
    admin = register(client, "Админ", "admin@example.com", "+79117770002", "admin")
    client_user = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    courier = register(client, "Иван", "ivan@example.com", "+79117770003", "courier")
    client_uid = user_id_of(client_user["access_token"])
    profile = seed_courier_profile(user_id_of(courier["access_token"]))
    order = seed_order(client_id=client_uid, status="in_transit", courier_id=profile)
    return {
        "admin": admin,
        "client": client_user,
        "courier": courier,
        "profile": profile,
        "order": order,
    }


def _route_for(profile: int) -> CourierRoute:
    payload = {**ROUTE_PAYLOAD, "courier_id": profile}
    return CourierRoute.model_validate(payload)


class TestOrderRouteEndpoint:
    def test_route_ok(self, client, route_env, routing):
        routing.route = _route_for(route_env["profile"])

        r = client.get(
            f"/v1/admin/orders/{route_env['order']}/route",
            headers=bearer(route_env["admin"]["access_token"]),
        )

        assert r.status_code == 200, r.text
        data = r.json()
        assert data["order_id"] == route_env["order"]
        assert data["courier_id"] == route_env["profile"]
        assert data["distance_km"] == 12.5
        assert data["duration_min"] == 35
        assert data["degraded"] is False
        assert data["built_at"] == "2026-12-07T12:00:00+00:00"
        assert len(data["stops"]) == 2
        assert data["stops"][0]["stop_type"] == "pickup"
        assert data["stops"][1]["seq"] == 2
        # Геометрия — GeoJSON [lon, lat], порядок не перепутан.
        assert data["geometry"]["type"] == "LineString"
        assert data["geometry"]["coordinates"][0] == [30.36, 59.92]
        # В dispatch сходили именно за курьером заказа.
        assert routing.requested == [route_env["profile"]]

    def test_route_unauthorized(self, client, route_env, routing):
        r = client.get(f"/v1/admin/orders/{route_env['order']}/route")
        assert r.status_code == 401

    def test_route_forbidden_for_client(self, client, route_env, routing):
        r = client.get(
            f"/v1/admin/orders/{route_env['order']}/route",
            headers=bearer(route_env["client"]["access_token"]),
        )
        assert r.status_code == 403

    def test_route_order_not_found(self, client, route_env, routing):
        r = client.get(
            "/v1/admin/orders/99999/route",
            headers=bearer(route_env["admin"]["access_token"]),
        )
        assert r.status_code == 404
        assert "not found" in r.json()["detail"].lower()

    def test_route_order_without_courier(self, client, route_env, routing):
        order = seed_order(client_id=None, status="created", courier_id=None)

        r = client.get(
            f"/v1/admin/orders/{order}/route",
            headers=bearer(route_env["admin"]["access_token"]),
        )

        assert r.status_code == 404
        assert "courier" in r.json()["detail"].lower()
        assert routing.requested == []  # в dispatch не ходили

    def test_route_not_built_yet(self, client, route_env, routing):
        routing.route = None  # dispatch ответил 404

        r = client.get(
            f"/v1/admin/orders/{route_env['order']}/route",
            headers=bearer(route_env["admin"]["access_token"]),
        )

        assert r.status_code == 404
        assert "route" in r.json()["detail"].lower()

    def test_route_dispatch_unavailable(self, client, route_env, routing):
        routing.error = RoutingUnavailableError("boom")

        r = client.get(
            f"/v1/admin/orders/{route_env['order']}/route",
            headers=bearer(route_env["admin"]["access_token"]),
        )

        assert r.status_code == 503
        assert "unavailable" in r.json()["detail"].lower()


def _client_with(handler) -> DispatchRouting:
    return DispatchRouting(
        base_url="http://dispatch.test",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


class TestDispatchRoutingClient:
    def test_parses_route(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/internal/routing/7"
            return httpx.Response(200, json={**ROUTE_PAYLOAD, "courier_id": 7})

        route = asyncio.run(_client_with(handler).get_route(7))

        assert route is not None
        assert route.courier_id == 7
        assert route.geometry is not None
        assert route.geometry.coordinates[0] == (30.36, 59.92)

    def test_404_means_no_route(self):
        route = asyncio.run(
            _client_with(lambda request: httpx.Response(404)).get_route(7)
        )
        assert route is None

    def test_500_is_unavailable(self):
        with pytest.raises(RoutingUnavailableError):
            asyncio.run(
                _client_with(lambda request: httpx.Response(500)).get_route(7)
            )

    def test_bad_contract_is_unavailable(self):
        with pytest.raises(RoutingUnavailableError):
            asyncio.run(
                _client_with(
                    lambda request: httpx.Response(200, json={"courier_id": 7})
                ).get_route(7)
            )

    def test_foreign_courier_id_is_unavailable(self):
        with pytest.raises(RoutingUnavailableError):
            asyncio.run(
                _client_with(
                    lambda request: httpx.Response(
                        200, json={**ROUTE_PAYLOAD, "courier_id": 99}
                    )
                ).get_route(7)
            )

    def test_network_error_is_unavailable(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("no route to host", request=request)

        with pytest.raises(RoutingUnavailableError):
            asyncio.run(_client_with(handler).get_route(7))
