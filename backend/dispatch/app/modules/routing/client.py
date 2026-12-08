from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from typing import Optional

import httpx
import redis.asyncio as redis

from common.config import REDIS_URL, YANDEX_GEOCODER_KEY
from common.geo import haversine_km

log = logging.getLogger(__name__)

_NORM_RE = re.compile(r"[^\w\s\.,\-]+", flags=re.UNICODE)
_WS_RE = re.compile(r"\s+")


@dataclass(slots=True)
class GeoPoint:
    lat: float
    lon: float
    source: str          # "yandex" | "cache" | "haversine"
    degraded: bool


class YandexGeocoderClient:
    BASE_URL = "https://geocode-maps.yandex.ru/1.x/"
    TIMEOUT = 2.0
    CACHE_TTL = 60 * 60 * 24 * 30

    def __init__(self) -> None:
        self._http: Optional[httpx.AsyncClient] = None
        self._redis: Optional[redis.Redis] = None

    async def _ensure_clients(self) -> None:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=self.TIMEOUT)
        # Кэш опционален: без REDIS_URL геокодер продолжает работать без кэша.
        if self._redis is None and REDIS_URL:
            self._redis = redis.from_url(REDIS_URL, decode_responses=True)

    async def close(self) -> None:
        if self._http:
            await self._http.aclose()
            self._http = None
        if self._redis:
            await self._redis.aclose()
            self._redis = None

    @staticmethod
    def _normalize(address: str) -> str:
        addr = address.lower().strip()
        addr = _NORM_RE.sub("", addr)
        addr = _WS_RE.sub(" ", addr)
        return addr

    def _cache_key(self, norm_addr: str) -> str:
        return f"geocode:{norm_addr}"

    async def _get_from_cache(self, norm_addr: str) -> Optional[GeoPoint]:
        if not self._redis:
            return None
        try:
            data = await self._redis.get(self._cache_key(norm_addr))
            if data:
                obj = json.loads(data)
                log.debug("Cache hit for %s", norm_addr)
                return GeoPoint(
                    lat=obj["lat"],
                    lon=obj["lon"],
                    source=obj["source"],
                    degraded=obj.get("degraded", False),
                )
        except Exception as e:
            log.warning("Redis get error: %s", e)
        return None

    async def _save_to_cache(self, norm_addr: str, point: GeoPoint) -> None:
        if not self._redis:
            return
        try:
            payload = {
                "lat": point.lat,
                "lon": point.lon,
                "source": point.source,
                "degraded": point.degraded,
            }
            await self._redis.setex(
                self._cache_key(norm_addr),
                self.CACHE_TTL,
                json.dumps(payload),
            )
            log.debug("Cached %s -> %s", norm_addr, point.source)
        except Exception as e:
            log.warning("Redis setex error: %s", e)

    def _haversine_fallback(self) -> GeoPoint:
        # центр СПб дефолтные координаты
        return GeoPoint(
            lat=59.9343,
            lon=30.3351,
            source="haversine",
            degraded=True,
        )

    async def geocode(self, address: str) -> GeoPoint:
        norm = self._normalize(address)

        await self._ensure_clients()
        cached = await self._get_from_cache(norm)
        if cached:
            return GeoPoint(
                lat=cached.lat,
                lon=cached.lon,
                source="cache",
                degraded=cached.degraded,
            )

        if YANDEX_GEOCODER_KEY:
            try:
                resp = await asyncio.wait_for(
                    self._http.get(
                        self.BASE_URL,
                        params={
                            "apikey": YANDEX_GEOCODER_KEY,
                            "geocode": address,
                            "format": "json",
                            "results": 1,
                            "lang": "ru_RU",
                        },
                    ),
                    timeout=3.0,
                )
                if resp.status_code == 429:
                    log.warning("Yandex 429 rate limit for %s", address)
                    return self._haversine_fallback()

                resp.raise_for_status()
                data = resp.json()

                # Парсим ответ Яндекса
                feature_members = (
                    data.get("response", {})
                    .get("GeoObjectCollection", {})
                    .get("featureMember", [])
                )
                if feature_members:
                    pos = feature_members[0]["GeoObject"]["Point"]["pos"]
                    lon_str, lat_str = pos.split()
                    point = GeoPoint(
                        lat=float(lat_str),
                        lon=float(lon_str),
                        source="yandex",
                        degraded=False,
                    )
                    await self._save_to_cache(norm, point)
                    return point

                log.warning("Yandex returned empty result for %s", address)

            except (httpx.TimeoutException, asyncio.TimeoutError):
                log.warning("Yandex timeout for %s", address)
            except httpx.HTTPStatusError as e:
                log.warning("Yandex HTTP error %s for %s", e.response.status_code, address)
            except Exception as e:
                log.warning("Yandex geocode error for %s: %s", address, e)
        else:
            log.debug("No Yandex key, using fallback for %s", address)

        fallback = self._haversine_fallback()
        return fallback


_geocoder_client: Optional[YandexGeocoderClient] = None


async def get_geocoder_client() -> YandexGeocoderClient:
    global _geocoder_client
    if _geocoder_client is None:
        _geocoder_client = YandexGeocoderClient()
    return _geocoder_client


async def close_geocoder_client() -> None:
    global _geocoder_client
    if _geocoder_client:
        await _geocoder_client.close()
        _geocoder_client = None
