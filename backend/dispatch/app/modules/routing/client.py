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
from common.geo import is_in_service_area, service_area_bbox

log = logging.getLogger(__name__)

_NORM_RE = re.compile(r"[^\w\s\.,\-]+", flags=re.UNICODE)
_WS_RE = re.compile(r"\s+")


@dataclass(slots=True)
class GeoPoint:
    found: bool
    lat: float | None
    lon: float | None
    source: str          # "yandex" | "cache" | "unavailable"
    degraded: bool       # True: координат нет, подставлять центр города нельзя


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
                lat, lon = obj.get("lat"), obj.get("lon")
                source = obj.get("source")

                # Старые записи с центром СПб (source=haversine) использовать нельзя:
                # это был не результат геокодинга, а выдуманная точка.
                if source == "haversine" or lat is None or lon is None:
                    log.warning("Ignoring invalid geocode cache entry for %s", norm_addr)
                    return None

                # Старый кэш мог сохранить точку вне зоны обслуживания (например,
                # результат нечёткого поиска Яндекса). Такую точку нельзя отдавать.
                if not is_in_service_area(lat, lon):
                    log.warning(
                        "Ignoring out_of_area geocode cache entry for %s: %s,%s",
                        norm_addr,
                        lat,
                        lon,
                    )
                    return None

                log.debug("Cache hit for %s", norm_addr)
                return GeoPoint(
                    found=True,
                    lat=lat,
                    lon=lon,
                    source=source,
                    degraded=obj.get("degraded", False),
                )
        except Exception as e:
            log.warning("Redis get error: %s", e)
        return None

    async def _save_to_cache(self, norm_addr: str, point: GeoPoint) -> None:
        if not self._redis or not point.found or point.lat is None or point.lon is None:
            return
        try:
            payload = {
                "found": True,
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

    @staticmethod
    def _not_found() -> GeoPoint:
        return GeoPoint(
            found=False,
            lat=None,
            lon=None,
            source="unavailable",
            degraded=True,
        )

    async def geocode(self, address: str) -> GeoPoint:
        norm = self._normalize(address)

        await self._ensure_clients()
        cached = await self._get_from_cache(norm)
        if cached:
            return GeoPoint(
                found=True,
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
                            # Сужаем поиск до зоны обслуживания: иначе Яндекс
                            # может подобрать «похожее» место в другом регионе.
                            "bbox": service_area_bbox().as_yandex(),
                        },
                    ),
                    timeout=3.0,
                )
                if resp.status_code == 429:
                    log.warning("Yandex 429 rate limit for %s", address)
                    return self._not_found()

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
                    lat, lon = float(lat_str), float(lon_str)

                    # bbox — фильтр запроса, но доверять только ему нельзя:
                    # проверяем итоговую точку до кэширования и ответа.
                    if not is_in_service_area(lat, lon):
                        log.warning(
                            "Geocode result out_of_area for %s: %s,%s",
                            address,
                            lat,
                            lon,
                        )
                        return self._not_found()

                    point = GeoPoint(
                        found=True,
                        lat=lat,
                        lon=lon,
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
            log.debug("No Yandex key, address not geocoded: %s", address)

        return self._not_found()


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
