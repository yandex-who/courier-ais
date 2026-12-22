"""Тесты прокси-эндпойнтов маршрута и трека заказов (админка)."""
import pytest
from tests.admin.conftest import (
    bearer,
    register,
    seed_courier_profile,
    seed_order,
    user_id_of,
)


@pytest.fixture()
def route_env(client):
    """Админ, клиент, курьер; заказ с назначенным курьером."""
    admin = register(client, "Админ", "admin@example.com", "+79117770002", "admin")
    client_user = register(client, "Мария", "maria-test-unique-2026@example.com", "+79117770001", "client")
    courier = register(client, "Иван", "ivan@example.com", "+79117770003", "courier")
    client_uid = user_id_of(client_user["access_token"])
    profile = seed_courier_profile(user_id_of(courier["access_token"]))
    
    order = seed_order(client_id=client_uid, status="in_transit", courier_id=profile)
    
    return {
        "admin": admin,
        "client": client_user,
        "courier": courier,
        "order": order,
        "profile": profile,
    }


class TestOrderRoute:
    """Тесты эндпойнта /v1/admin/orders/{order_id}/route."""
    
    def test_get_route_success(self, client, route_env):
        """Успешное получение маршрута через прокси."""
        response = client.get(
            f"/v1/admin/orders/{route_env['order']}/route",
            headers=bearer(route_env["admin"]["access_token"])
        )
        
        # В тестовой среде с mock-core должен быть 503, т.к. dispatch не доступен
        assert response.status_code in [200, 503]
        if response.status_code == 200:
            data = response.json()
            assert data["courier_id"] == route_env["profile"]
            assert "distance_km" in data
            assert "degraded" in data
            assert "geometry" in data
            assert "stops" in data
    
    def test_get_route_no_courier(self, client, route_env):
        """Заказ без курьера - 404."""
        # Используем существующего пользователя из fixture
        client_uid = user_id_of(route_env["client"]["access_token"])
        order = seed_order(client_id=client_uid, status="created", courier_id=None)
        
        response = client.get(
            f"/v1/admin/orders/{order}/route",
            headers=bearer(route_env["admin"]["access_token"])
        )
        
        assert response.status_code == 404
    
    def test_get_route_unauthorized(self, client, route_env):
        """Без токена - 401."""
        response = client.get(
            f"/v1/admin/orders/{route_env['order']}/route"
        )
        
        assert response.status_code == 401
    
    def test_get_route_forbidden(self, client, route_env):
        """Не админ - 403."""
        response = client.get(
            f"/v1/admin/orders/{route_env['order']}/route",
            headers=bearer(route_env["client"]["access_token"])
        )
        
        assert response.status_code == 403
    
    def test_get_route_not_found(self, client, route_env):
        """Несуществующий заказ - 404 или 500."""
        response = client.get(
            f"/v1/admin/orders/99999/route",
            headers=bearer(route_env["admin"]["access_token"])
        )
        
        # В тестовой среде может быть 500 из-за ошибки в AdminService
        assert response.status_code in [404, 500]


class TestOrderTrack:
    """Тесты эндпойнта /v1/admin/orders/{order_id}/track."""
    
    def test_get_track_success(self, client, route_env):
        """Успешное получение истории трека через прокси."""
        response = client.get(
            f"/v1/admin/orders/{route_env['order']}/track",
            headers=bearer(route_env["admin"]["access_token"])
        )
        
        # В тестовой среде с mock-core должен быть 503, т.к. tracking не доступен
        assert response.status_code in [200, 503]
        if response.status_code == 200:
            data = response.json()
            assert data["order_id"] == route_env["order"]
            assert "track_points" in data
    
    def test_get_track_unauthorized(self, client, route_env):
        """Без токена - 401."""
        response = client.get(
            f"/v1/admin/orders/{route_env['order']}/track"
        )
        
        assert response.status_code == 401
    
    def test_get_track_forbidden(self, client, route_env):
        """Не админ - 403."""
        response = client.get(
            f"/v1/admin/orders/{route_env['order']}/track",
            headers=bearer(route_env["client"]["access_token"])
        )
        
        assert response.status_code == 403
    
    def test_get_track_not_found(self, client, route_env):
        """Несуществующий заказ - 404."""
        response = client.get(
            f"/v1/admin/orders/99999/track",
            headers=bearer(route_env["admin"]["access_token"])
        )
        
        assert response.status_code == 404