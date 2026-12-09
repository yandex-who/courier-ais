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

            assert point.found is True
            assert point.lat == 59.9355
            assert point.lon == 30.3257
            assert point.source == "yandex"
            assert point.degraded is False

            # Проверяем, что сохранили в кэш
            mock_redis.setex.assert_called_once()
            call_args = mock_redis.setex.call_args
            assert call_args[0][0] == "geocode:невский пр., д. 28"
            cached_data = json.loads(call_args[0][2])
            assert cached_data["found"] is True
            assert cached_data["source"] == "yandex"

            # Запрос к Яндексу ограничен зоной обслуживания.
            params = mock_http.get.call_args.kwargs["params"]
            assert params["bbox"] == "27.5,58.4~36.0,61.8"

    @pytest.mark.asyncio
    async def test_yandex_out_of_area_is_not_found(self, geocoder_client, mock_http, mock_redis):
        """Яндекс вернул точку вне зоны -> found=false, точка не кэшируется."""
        with patch.object(geocoder_client, "_http", mock_http), \
             patch.object(geocoder_client, "_redis", mock_redis), \
             patch("app.modules.routing.client.YANDEX_GEOCODER_KEY", "test-key"):

            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {
                "response": {
                    "GeoObjectCollection": {
                        "featureMember": [{
                            "GeoObject": {
                                "Point": {"pos": "-73.9578 45.3924"}  # Монреаль
                            }
                        }]
                    }
                }
            }
            mock_http.get.return_value = mock_resp

            point = await geocoder_client.geocode("qzxqzxqzx-qzxqzx, д. 999999")

            assert point.found is False
            assert point.lat is None
            assert point.lon is None
            assert point.source == "unavailable"
            assert point.degraded is True
            mock_redis.setex.assert_not_called()

    @pytest.mark.asyncio
    async def test_yandex_timeout(self, geocoder_client, mock_http, mock_redis):
        """Таймаут Яндекса -> found=false, координат нет, degraded=True."""
        with patch.object(geocoder_client, "_http", mock_http), \
             patch.object(geocoder_client, "_redis", mock_redis), \
             patch("app.modules.routing.client.YANDEX_GEOCODER_KEY", "test-key"):

            mock_http.get.side_effect = httpx.TimeoutException("Timeout")

            point = await geocoder_client.geocode("Невский пр., д. 28")

            assert point.found is False
            assert point.lat is None
            assert point.lon is None
            assert point.source == "unavailable"
            assert point.degraded is True
            # Не кэшируем отрицательный результат
            mock_redis.setex.assert_not_called()

    @pytest.mark.asyncio
    async def test_yandex_429(self, geocoder_client, mock_http, mock_redis):
        """429 Rate Limit -> found=false, координат нет, degraded=True."""
        with patch.object(geocoder_client, "_http", mock_http), \
             patch.object(geocoder_client, "_redis", mock_redis), \
             patch("app.modules.routing.client.YANDEX_GEOCODER_KEY", "test-key"):

            mock_resp = MagicMock()
            mock_resp.status_code = 429
            mock_http.get.return_value = mock_resp

            point = await geocoder_client.geocode("Невский пр., д. 28")

            assert point.found is False
            assert point.lat is None
            assert point.lon is None
            assert point.source == "unavailable"
            assert point.degraded is True

    @pytest.mark.asyncio
    async def test_yandex_no_key(self, geocoder_client, mock_http, mock_redis):
        """Нет ключа -> found=false, координат нет, degraded=True."""
        with patch.object(geocoder_client, "_http", mock_http), \
             patch.object(geocoder_client, "_redis", mock_redis), \
             patch("app.modules.routing.client.YANDEX_GEOCODER_KEY", ""):

            point = await geocoder_client.geocode("Невский пр., д. 28")

            assert point.found is False
            assert point.lat is None
            assert point.lon is None
            assert point.source == "unavailable"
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

            assert point.found is True
            assert point.lat == 59.93
            assert point.lon == 30.33
            assert point.source == "cache"
            assert point.degraded is False

            # HTTP не вызывался
            mock_http.get.assert_not_called()

    @pytest.mark.asyncio
    async def test_out_of_area_cache_is_ignored(self, geocoder_client, mock_http, mock_redis):
        """Точка вне зоны из старого кэша не отдаётся клиенту."""
        with patch.object(geocoder_client, "_http", mock_http), \
             patch.object(geocoder_client, "_redis", mock_redis), \
             patch("app.modules.routing.client.YANDEX_GEOCODER_KEY", ""):

            mock_redis.get.return_value = json.dumps({
                "found": True,
                "lat": 45.3924,
                "lon": -73.9578,
                "source": "yandex",
                "degraded": False,
            })

            point = await geocoder_client.geocode("qzxqzxqzx-qzxqzx, д. 999999")

            assert point.found is False
            assert point.lat is None
            assert point.lon is None
            assert point.source == "unavailable"
            assert point.degraded is True

    @pytest.mark.asyncio
    async def test_old_haversine_cache_is_ignored(self, geocoder_client, mock_http, mock_redis):
        """Старый кэш с центром СПб не используется: координат у адреса по-прежнему нет."""
        with patch.object(geocoder_client, "_http", mock_http), \
             patch.object(geocoder_client, "_redis", mock_redis), \
             patch("app.modules.routing.client.YANDEX_GEOCODER_KEY", ""):

            mock_redis.get.return_value = json.dumps({
                "lat": 59.9343,
                "lon": 30.3351,
                "source": "haversine",
                "degraded": True,
            })

            point = await geocoder_client.geocode("Невский пр., д. 28")

            assert point.found is False
            assert point.lat is None
            assert point.lon is None
            assert point.source == "unavailable"
            assert point.degraded is True

    @pytest.mark.asyncio
    async def test_offline_mode(self, geocoder_client, mock_http, mock_redis):
        """Нет интернета -> не 500 и не фейковые координаты, а found=false."""
        with patch.object(geocoder_client, "_http", mock_http), \
             patch.object(geocoder_client, "_redis", mock_redis), \
             patch("app.modules.routing.client.YANDEX_GEOCODER_KEY", "test-key"):

            mock_http.get.side_effect = httpx.ConnectError("Network unreachable")

            point = await geocoder_client.geocode("Невский пр., д. 28")

            assert point.found is False
            assert point.lat is None
            assert point.lon is None
            assert point.source == "unavailable"
            assert point.degraded is True
            # Не бросает исключение

    @pytest.mark.asyncio
    async def test_yandex_empty_result(self, geocoder_client, mock_http, mock_redis):
        """Пустой результат Яндекса -> found=false, а не центр города."""
        with patch.object(geocoder_client, "_http", mock_http), \
             patch.object(geocoder_client, "_redis", mock_redis), \
             patch("app.modules.routing.client.YANDEX_GEOCODER_KEY", "test-key"):

            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {
                "response": {"GeoObjectCollection": {"featureMember": []}}
            }
            mock_http.get.return_value = mock_resp

            point = await geocoder_client.geocode("Несуществующий адрес")

            assert point.found is False
            assert point.lat is None
            assert point.lon is None
            assert point.source == "unavailable"
            assert point.degraded is True


class TestGeocodeResponse:
    """Контракт ответа: found=false несовместим с координатами, found=true — наоборот."""

    def test_not_found_has_null_coordinates(self):
        from app.modules.routing.schemas import GeocodeResponse

        response = GeocodeResponse(
            found=False,
            lat=None,
            lon=None,
            source="unavailable",
            degraded=True,
        )
        assert response.lat is None and response.lon is None

    def test_found_requires_coordinates(self):
        from app.modules.routing.schemas import GeocodeResponse

        with pytest.raises(ValueError):
            GeocodeResponse(found=True, lat=None, lon=None, source="yandex", degraded=False)

    def test_not_found_requires_degraded(self):
        from app.modules.routing.schemas import GeocodeResponse

        with pytest.raises(ValueError):
            GeocodeResponse(found=False, lat=None, lon=None, source="unavailable", degraded=False)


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