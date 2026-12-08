"""
Тесты YandexGeocoderClient: все ветки (успех, таймаут, 429, нет ключа, кэш, офлайн).
"""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
import pytest_asyncio
import redis.asyncio as redis

from app.modules.routing.client import YandexGeocoderClient, get_geocoder_client, close_geocoder_client


@pytest_asyncio.fixture
async def geocoder_client():
    """Создаёт клиент и закрывает после теста."""
    client = YandexGeocoderClient()
    yield client
    await client.close()


@pytest.fixture
def mock_redis():
    """Мок Redis клиента."""
    m = AsyncMock(spec=redis.Redis)
    m.get = AsyncMock(return_value=None)
    m.setex = AsyncMock()
    m.aclose = AsyncMock()
    return m


@pytest.fixture
def mock_http():
    """Мок httpx.AsyncClient."""
    m = AsyncMock(spec=httpx.AsyncClient)
    m.get = AsyncMock()
    m.aclose = AsyncMock()
    return m


class TestYandexGeocoderClient:
    @pytest.mark.asyncio
    async def test_yandex_success(self, geocoder_client, mock_http, mock_redis):
        """Успешный ответ от Яндекса -> source=yandex, degraded=False."""
        with patch.object(geocoder_client, "_http", mock_http), \
             patch.object(geocoder_client, "_redis", mock_redis), \
             patch("app.modules.routing.client.YANDEX_GEOCODER_KEY", "test-key"):

            # Мок ответа Яндекса
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {
                "response": {
                    "GeoObjectCollection": {
                        "featureMember": [{
                            "GeoObject": {
                                "Point": {"pos": "30.3257 59.9355"}  # lon lat
                            }
                        }]
                    }
                }
            }
            mock_http.get.return_value = mock_resp

            point = await geocoder_client.geocode("Невский пр., д. 28")

            assert point.lat == 59.9355
            assert point.lon == 30.3257
            assert point.source == "yandex"
            assert point.degraded is False

            # Проверяем, что сохранили в кэш
            mock_redis.setex.assert_called_once()
            call_args = mock_redis.setex.call_args
            assert call_args[0][0] == "geocode:невский пр., д. 28"
            cached_data = json.loads(call_args[0][2])
            assert cached_data["source"] == "yandex"

    @pytest.mark.asyncio
    async def test_yandex_timeout(self, geocoder_client, mock_http, mock_redis):
        """Таймаут Яндекса -> fallback haversine, degraded=True."""
        with patch.object(geocoder_client, "_http", mock_http), \
             patch.object(geocoder_client, "_redis", mock_redis), \
             patch("app.modules.routing.client.YANDEX_GEOCODER_KEY", "test-key"):

            mock_http.get.side_effect = httpx.TimeoutException("Timeout")

            point = await geocoder_client.geocode("Невский пр., д. 28")

            assert point.source == "haversine"
            assert point.degraded is True
            # Координаты центра СПб
            assert point.lat == 59.9343
            assert point.lon == 30.3351

    @pytest.mark.asyncio
    async def test_yandex_429(self, geocoder_client, mock_http, mock_redis):
        """429 Rate Limit -> fallback haversine, degraded=True."""
        with patch.object(geocoder_client, "_http", mock_http), \
             patch.object(geocoder_client, "_redis", mock_redis), \
             patch("app.modules.routing.client.YANDEX_GEOCODER_KEY", "test-key"):

            mock_resp = MagicMock()
            mock_resp.status_code = 429
            mock_http.get.return_value = mock_resp

            point = await geocoder_client.geocode("Невский пр., д. 28")

            assert point.source == "haversine"
            assert point.degraded is True

    @pytest.mark.asyncio
    async def test_yandex_no_key(self, geocoder_client, mock_http, mock_redis):
        """Нет ключа -> сразу fallback haversine, degraded=True."""
        with patch.object(geocoder_client, "_http", mock_http), \
             patch.object(geocoder_client, "_redis", mock_redis), \
             patch("app.modules.routing.client.YANDEX_GEOCODER_KEY", ""):

            point = await geocoder_client.geocode("Невский пр., д. 28")

            assert point.source == "haversine"
            assert point.degraded is True
            # HTTP не вызывался
            mock_http.get.assert_not_called()

    @pytest.mark.asyncio
    async def test_cache_hit(self, geocoder_client, mock_http, mock_redis):
        """Кэш попадание -> source=cache, HTTP не вызывается."""
        with patch.object(geocoder_client, "_http", mock_http), \
             patch.object(geocoder_client, "_redis", mock_redis), \
             patch("app.modules.routing.client.YANDEX_GEOCODER_KEY", "test-key"):

            # Возвращаем закешированное значение
            cached_payload = json.dumps({
                "lat": 59.93,
                "lon": 30.33,
                "source": "yandex",
                "degraded": False,
            })
            mock_redis.get.return_value = cached_payload

            point = await geocoder_client.geocode("Невский пр., д. 28")

            assert point.lat == 59.93
            assert point.lon == 30.33
            assert point.source == "cache"
            assert point.degraded is False

            # HTTP не вызывался
            mock_http.get.assert_not_called()

    @pytest.mark.asyncio
    async def test_offline_mode(self, geocoder_client, mock_http, mock_redis):
        """Нет интернета (любая ошибка сети) -> не 500, а degraded haversine."""
        with patch.object(geocoder_client, "_http", mock_http), \
             patch.object(geocoder_client, "_redis", mock_redis), \
             patch("app.modules.routing.client.YANDEX_GEOCODER_KEY", "test-key"):

            mock_http.get.side_effect = httpx.ConnectError("Network unreachable")

            point = await geocoder_client.geocode("Невский пр., д. 28")

            assert point.source == "haversine"
            assert point.degraded is True
            # Не бросает исключение


class TestNormalization:
    """Тесты нормализации адреса для ключа кэша."""

    def test_normalize_basic(self):
        client = YandexGeocoderClient()
        assert client._normalize("Невский пр., д. 28") == "невский пр., д. 28"

    def test_normalize_extra_spaces(self):
        client = YandexGeocoderClient()
        # Нормализация схлопывает пробелы, но оставляет пробел перед запятой если он был
        result = client._normalize("  Невский   пр.  ,  д. 28  ")
        assert result == "невский пр. , д. 28"

    def test_normalize_special_chars(self):
        client = YandexGeocoderClient()
        assert client._normalize("Невский пр. №28!@#") == "невский пр. 28"

    def test_normalize_case(self):
        client = YandexGeocoderClient()
        assert client._normalize("НЕВСКИЙ ПР. 28") == "невский пр. 28"