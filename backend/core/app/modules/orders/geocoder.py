"""Клиент геокодера dispatch для core (M3 + M8): текст адреса → координаты.

Контракт внутренней ручки dispatch (скрыта из OpenAPI, снаружи nginx
отдаёт 404 на /internal/*):

    POST {DISPATCH_URL}/internal/routing/geocode
    {"address": "Невский проспект, 28, Санкт-Петербург"}
    → 200 {"found": true, "lat": 59.9358, "lon": 30.325875,
           "source": "yandex" | "cache", "degraded": false}

    Ненайденный/негеокодированный адрес (нет ключа, таймаут, 429, вне зоны
    обслуживания) приходит тем же 200 с found=false, degraded=true и без
    координат — для core это GeocodeNotFoundError (→ 422).

Сетевые ошибки, таймаут и не-200 ответ — GeocoderUnavailableError (→ 503).
Кэш (Redis, 30 дней) и проверка зоны живут в dispatch — здесь их нет.
"""
from __future__ import annotations

import logging

import httpx

from common import config

log = logging.getLogger(__name__)


class GeocodeNotFoundError(Exception):
    """Адрес не геокодирован (found=false, degraded=true) — → 422."""


class GeocoderUnavailableError(Exception):
    """Геокодер dispatch недоступен/ответил не по контракту — → 503."""


class DispatchGeocoder:
    """HTTP-клиент POST /internal/routing/geocode.

    Один AsyncClient на процесс (создаётся лениво, закрывается в lifespan
    приложения через close_geocoder). Таймаут чуть больше внутреннего
    таймаута dispatch на Яндекс (2 с), чтобы успеть получить его ответ.
    """

    PATH = "/internal/routing/geocode"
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

    async def geocode(self, address: str) -> tuple[float, float]:
        """Вернуть (lat, lon) или поднять GeocodeNotFoundError/GeocoderUnavailableError."""
        client = await self._get_client()
        try:
            response = await client.post(
                f"{self.base_url}{self.PATH}",
                json={"address": address},
            )
        except httpx.HTTPError as exc:
            log.warning(
                "geocoder unavailable for %r: %s", address, type(exc).__name__
            )
            raise GeocoderUnavailableError(
                f"dispatch geocode: {type(exc).__name__}"
            ) from exc

        if response.status_code != 200:
            log.warning(
                "geocoder HTTP %s for %r", response.status_code, address
            )
            raise GeocoderUnavailableError(
                f"dispatch geocode: HTTP {response.status_code}"
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise GeocoderUnavailableError(
                "dispatch geocode: ответ не JSON"
            ) from exc
        if not isinstance(data, dict):
            raise GeocoderUnavailableError("dispatch geocode: ответ не по контракту")

        if not data.get("found"):
            raise GeocodeNotFoundError(address)

        lat, lon = data.get("lat"), data.get("lon")
        try:
            lat_f, lon_f = float(lat), float(lon)
        except (TypeError, ValueError) as exc:
            raise GeocoderUnavailableError(
                "dispatch geocode: found=true без координат"
            ) from exc
        if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0):
            raise GeocoderUnavailableError(
                "dispatch geocode: координаты вне допустимых диапазонов"
            )
        return lat_f, lon_f


_geocoder: DispatchGeocoder | None = None


def get_geocoder() -> DispatchGeocoder:
    """FastAPI-зависимость: один клиент геокодера на процесс."""
    global _geocoder
    if _geocoder is None:
        _geocoder = DispatchGeocoder()
    return _geocoder


async def close_geocoder() -> None:
    """Закрыть HTTP-клиент геокодера на shutdown приложения (lifespan)."""
    global _geocoder
    if _geocoder is not None:
        await _geocoder.close()
        _geocoder = None
