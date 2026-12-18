"""Тесты публичного API приёма геопозиции курьера."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.db.session import get_session
from app.main import app
from app.modules.ingest.schemas import TrackPointBatchResult
from common.config import JWT_ALGORITHM, JWT_SECRET
from common.enums import Role
from common.security import create_access_token

COURIER_ID = 42   # core.couriers.id (claim courier_id)
USER_ID = 501     # core.users.id (claim sub) — намеренно другой


def make_token(
    role: Role = Role.COURIER,
    user_id: int = USER_ID,
    courier_id: int | None = COURIER_ID,
) -> str:
    return create_access_token(
        user_id, role, JWT_SECRET, algorithm=JWT_ALGORITHM, courier_id=courier_id
    )


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def point_payload(**overrides) -> dict:
    payload = {
        "lat": 59.93,
        "lon": 30.34,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "order_id": 1050,
    }
    payload.update(overrides)
    return payload


@pytest.fixture
def client():
    async def fake_session():
        yield None

    # Приложение подключено к lifespan (фоновые слушатели Redis/RabbitMQ и
    # retention). В юнит-тестах внешние сервисы недоступны — подменяем запуск
    # фоновых задач, чтобы TestClient не пытался открыть реальные соединения.
    app.dependency_overrides[get_session] = fake_session
    with (
        patch("app.main.connect", AsyncMock(return_value=AsyncMock())),
        patch("app.main.run_redis_listener", AsyncMock()),
        patch("app.main.run_status_listener", AsyncMock()),
        patch("app.main.run_daily", AsyncMock()),
    ):
        with TestClient(app) as test_client:
            yield test_client
    app.dependency_overrides.clear()


class TestPublicPointAuth:
    def test_no_token_returns_401(self, client):
        response = client.post("/v1/tracking/points", json=point_payload())

        assert response.status_code == 401

    def test_no_token_takes_precedence_over_body_validation(self, client):
        response = client.post(
            "/v1/tracking/points",
            json=point_payload(courier_id=999),
        )

        assert response.status_code == 401

    def test_invalid_token_returns_401(self, client):
        response = client.post(
            "/v1/tracking/points",
            headers=auth("not-a-jwt"),
            json=point_payload(),
        )

        assert response.status_code == 401

    def test_expired_token_returns_401(self, client):
        expired = create_access_token(
            COURIER_ID,
            Role.COURIER,
            JWT_SECRET,
            ttl_minutes=-1,
            algorithm=JWT_ALGORITHM,
        )
        response = client.post(
            "/v1/tracking/points",
            headers=auth(expired),
            json=point_payload(),
        )

        assert response.status_code == 401

    def test_non_courier_role_returns_403(self, client):
        response = client.post(
            "/v1/tracking/points",
            headers=auth(make_token(role=Role.CLIENT)),
            json=point_payload(),
        )

        assert response.status_code == 403

    def test_batch_non_courier_role_returns_403(self, client):
        response = client.post(
            "/v1/tracking/points/batch",
            headers=auth(make_token(role=Role.ADMIN)),
            json={"points": [point_payload()]},
        )

        assert response.status_code == 403

    def test_courier_without_courier_id_claim_returns_403(self, client):
        """sub — это users.id; без claim courier_id писать позицию некуда."""
        response = client.post(
            "/v1/tracking/points",
            headers=auth(make_token(courier_id=None)),
            json=point_payload(),
        )

        assert response.status_code == 403

    def test_batch_courier_without_courier_id_claim_returns_403(self, client):
        response = client.post(
            "/v1/tracking/points/batch",
            headers=auth(make_token(courier_id=None)),
            json={"points": [point_payload()]},
        )

        assert response.status_code == 403


class TestPublicSinglePoint:
    @patch("app.modules.ingest.public_api.ingest_point", new_callable=AsyncMock)
    def test_courier_id_comes_from_claim_not_sub(self, mock_ingest, client):
        mock_ingest.return_value = True

        response = client.post(
            "/v1/tracking/points",
            headers=auth(make_token()),
            json=point_payload(),
        )

        assert response.status_code == 201
        assert response.json()["inserted"] is True
        assert response.json()["courier_id"] == COURIER_ID

        point = mock_ingest.call_args.args[1]
        assert point.courier_id == COURIER_ID

    @patch("app.modules.ingest.public_api.ingest_point", new_callable=AsyncMock)
    def test_duplicate_is_not_an_error(self, mock_ingest, client):
        mock_ingest.return_value = False

        response = client.post(
            "/v1/tracking/points",
            headers=auth(make_token()),
            json=point_payload(),
        )

        assert response.status_code == 201
        assert response.json()["inserted"] is False

    def test_courier_id_in_body_returns_422(self, client):
        response = client.post(
            "/v1/tracking/points",
            headers=auth(make_token()),
            json=point_payload(courier_id=999),
        )

        assert response.status_code == 422

    def test_invalid_coordinates_return_422(self, client):
        response = client.post(
            "/v1/tracking/points",
            headers=auth(make_token()),
            json=point_payload(lat=100),
        )

        assert response.status_code == 422

    @patch("app.modules.ingest.public_api.ingest_point", new_callable=AsyncMock)
    def test_service_validation_error_returns_422(self, mock_ingest, client):
        mock_ingest.side_effect = ValueError("recorded_at в будущем")

        response = client.post(
            "/v1/tracking/points",
            headers=auth(make_token()),
            json=point_payload(),
        )

        assert response.status_code == 422
        assert "recorded_at" in response.json()["detail"]


class TestPublicBatch:
    @patch("app.modules.ingest.public_api.ingest_batch", new_callable=AsyncMock)
    def test_courier_id_from_claim_applied_to_all_points(self, mock_ingest, client):
        mock_ingest.return_value = TrackPointBatchResult(
            inserted=2, duplicates=0, total=2
        )

        response = client.post(
            "/v1/tracking/points/batch",
            headers=auth(make_token()),
            json={"points": [point_payload(), point_payload(lat=59.94)]},
        )

        assert response.status_code == 201
        assert response.json() == {"inserted": 2, "duplicates": 0, "total": 2}

        batch = mock_ingest.call_args.args[1]
        assert all(point.courier_id == COURIER_ID for point in batch.points)

    def test_courier_id_inside_point_returns_422(self, client):
        response = client.post(
            "/v1/tracking/points/batch",
            headers=auth(make_token()),
            json={"points": [point_payload(courier_id=999)]},
        )

        assert response.status_code == 422

    def test_courier_id_at_batch_root_returns_422(self, client):
        response = client.post(
            "/v1/tracking/points/batch",
            headers=auth(make_token()),
            json={"courier_id": 999, "points": [point_payload()]},
        )

        assert response.status_code == 422

    def test_batch_limit_is_1000(self, client):
        response = client.post(
            "/v1/tracking/points/batch",
            headers=auth(make_token()),
            json={"points": [point_payload() for _ in range(1001)]},
        )

        assert response.status_code == 422
