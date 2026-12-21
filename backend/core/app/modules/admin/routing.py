"""Клиент маршрутов dispatch для core (M8): геометрия маршрута курьера.

Контракт внутренней ручки dispatch (скрыта из OpenAPI, снаружи nginx
отдаёт 404 на /internal/*):

    GET {DISPATCH_URL}/internal/routing/{courier_id}
    → 200 {"courier_id": 12, "distance_km": 12.5, "duration_min": 35,
           "degraded": false,
           "stops": [{"order_id": 15, "stop_type": "pickup",
                      "address_text": "Невский пр., д. 28",
                      "lat": 59.9355, "lon": 30.3257, "seq": 1,
                      "degraded": false}],
           "geometry": {"type": "LineString",
                        "coordinates": [[30.3257, 59.9355], ...]},
           "built_at": "2026-12-07T12:00:00+00:00"}
    → 404 — маршрут ещё не построен (нет событий/у курьера нет заказов)

Координаты в geometry — GeoJSON [lon, lat] (не lat, lon!).

Сетевые ошибки, таймаут, не-200 и ответ не по контракту —
RoutingUnavailableError (API отдаёт 503). 404 — штатный «маршрута нет»
(get_route возвращает None), как у TrackingPositions.

Клиент живёт один на процесс (get_routing), закрывается в lifespan
приложения (close_routing); в тестах подменяется через
app.dependency_overrides[get_routing] — без сети.
"""
from __future__ import annotations

import logging

import httpx
from pydantic import ValidationError

from common import config

from app.modules.admin.schemas import CourierRoute

log = logging.getLogger(__name__)


class RoutingUnavailableError(Exception):
    """Сервис маршрутов dispatch недоступен/ответил не по контракту (→ 503)."""


class DispatchRouting:
    """HTTP-клиент GET /internal/routing/{courier_id}."""

    PATH = "/internal/routing/{courier_id}"
    TIMEOUT = 4.0

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = TIMEOUT,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = (base_url or config.DISPATCH_URL).rstrip("/")
        self.timeout = timeout
        self._client = client

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.timeout)
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def get_route(self, courier_id: int) -> CourierRoute | None:
        """Маршрут курьера или None (dispatch ответил 404 — ещё не построен)."""
        client = await self._get_client()
        try:
            response = await client.get(
                f"{self.base_url}{self.PATH.format(courier_id=courier_id)}"
            )
        except httpx.HTTPError as exc:
            log.warning(
                "routing unavailable for courier %s: %s",
                courier_id,
                type(exc).__name__,
            )
            raise RoutingUnavailableError(
                f"dispatch routing: {type(exc).__name__}"
            ) from exc

        if response.status_code == 404:
            return None  # маршрут ещё не построен — штатно
        if response.status_code != 200:
            log.warning(
                "routing for courier %s: HTTP %s",
                courier_id,
                response.status_code,
            )
            raise RoutingUnavailableError(
                f"dispatch routing: HTTP {response.status_code}"
            )

        try:
            data = response.json()
            route = CourierRoute.model_validate(data)
        except (ValueError, ValidationError) as exc:
            log.warning(
                "routing for courier %s: ответ не по контракту (%s)",
                courier_id,
                exc,
            )
            raise RoutingUnavailableError(
                "dispatch routing: ответ не по контракту"
            ) from exc

        if route.courier_id != courier_id:
            log.warning(
                "routing for courier %s: в ответе чужой courier_id=%s",
                courier_id,
                route.courier_id,
            )
            raise RoutingUnavailableError(
                "dispatch routing: чужой courier_id в ответе"
            )
        return route


_routing: DispatchRouting | None = None


def get_routing() -> DispatchRouting:
    """FastAPI-зависимость: один клиент маршрутов dispatch на процесс."""
    global _routing
    if _routing is None:
        _routing = DispatchRouting()
    return _routing


async def close_routing() -> None:
    """Закрыть HTTP-клиент маршрутов на shutdown приложения (lifespan)."""
    global _routing
    if _routing is not None:
        await _routing.close()
        _routing = None
