"""
Тесты ingest: одиночная точка, пакет, идемпотентность, валидация, Redis TTL.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import redis.asyncio as redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ingest.schemas import TrackPointIn, TrackPointBatchIn
from app.modules.ingest.service import (
    ingest_point,
    ingest_batch,
    get_latest_position_from_redis,
    _validate_point,
)


class TestValidatePoint:
    """Тесты валидации точки."""

    def test_valid_point(self):
        """Валидная точка проходит."""
        point = TrackPointIn(
            courier_id=12,
            lat=59.93,
            lon=30.34,
            recorded_at=datetime.now(timezone.utc),
        )
        _validate_point(point, datetime.now(timezone.utc))  # не должно бросать

    def test_future_recorded_at_rejected(self):
        """recorded_at в будущем → ValueError."""
        future = datetime.now(timezone.utc) + timedelta(seconds=120)
        point = TrackPointIn(
            courier_id=12,
            lat=59.93,
            lon=30.34,
            recorded_at=future,
        )
        with pytest.raises(ValueError, match="recorded_at в будущем"):
            _validate_point(point, datetime.now(timezone.utc))

    def test_future_within_drift_allowed(self):
        """recorded_at в будущем в пределах дрифта (60с) → проходит."""
        future = datetime.now(timezone.utc) + timedelta(seconds=30)
        point = TrackPointIn(
            courier_id=12,
            lat=59.93,
            lon=30.34,
            recorded_at=future,
        )
        _validate_point(point, datetime.now(timezone.utc))  # не должно бросать


class TestIngestPoint:
    """Тесты приёма одиночной точки."""

    @pytest.fixture
    def mock_session(self):
        return AsyncMock(spec=AsyncSession)

    @pytest.fixture
    def mock_redis(self):
        m = AsyncMock(spec=redis.Redis)
        m.setex = AsyncMock()
        m.publish = AsyncMock()
        m.get = AsyncMock(return_value=None)
        m.aclose = AsyncMock()
        return m

    @pytest.mark.asyncio
    async def test_single_point_inserted(self, mock_session, mock_redis):
        """Одиночная точка вставляется, возвращает True."""
        with patch("app.modules.ingest.service.upsert_points", new_callable=AsyncMock) as mock_upsert, \
             patch("app.modules.ingest.service._get_redis", return_value=mock_redis):

            mock_upsert.return_value = (1, 0)  # inserted=1, duplicates=0

            point = TrackPointIn(
                courier_id=12,
                lat=59.93,
                lon=30.34,
                recorded_at=datetime.now(timezone.utc),
            )

            result = await ingest_point(mock_session, point)

            assert result is True
            mock_upsert.assert_called_once()
            mock_redis.setex.assert_called_once()
            mock_redis.publish.assert_called_once()

            channel, payload = mock_redis.publish.call_args.args
            assert channel == "tracking:live:12"
            assert json.loads(payload)["lat"] == 59.93

    @pytest.mark.asyncio
    async def test_duplicate_point_returns_false(self, mock_session, mock_redis):
        """Дубликат (ON CONFLICT) → возвращает False."""
        with patch("app.modules.ingest.service.upsert_points", new_callable=AsyncMock) as mock_upsert, \
             patch("app.modules.ingest.service._get_redis", return_value=mock_redis):

            mock_upsert.return_value = (0, 1)  # inserted=0, duplicates=1

            point = TrackPointIn(
                courier_id=12,
                lat=59.93,
                lon=30.34,
                recorded_at=datetime.now(timezone.utc),
            )

            result = await ingest_point(mock_session, point)

            assert result is False
            mock_upsert.assert_called_once()
            # Redis не обновляется при дубликате
            mock_redis.setex.assert_not_called()
            mock_redis.publish.assert_not_called()


class TestIngestBatch:
    """Тесты пакетного приёма."""

    @pytest.fixture
    def mock_session(self):
        return AsyncMock(spec=AsyncSession)

    @pytest.fixture
    def mock_redis(self):
        m = AsyncMock(spec=redis.Redis)
        m.setex = AsyncMock()
        m.publish = AsyncMock()
        m.aclose = AsyncMock()
        return m

    def make_point(self, courier_id: int, recorded_at: datetime | None = None, **kwargs) -> TrackPointIn:
        return TrackPointIn(
            courier_id=courier_id,
            lat=59.93,
            lon=30.34,
            recorded_at=recorded_at or datetime.now(timezone.utc),
            **kwargs,
        )

    @pytest.mark.asyncio
    async def test_batch_all_inserted(self, mock_session, mock_redis):
        """Все точки вставлены."""
        with patch("app.modules.ingest.service.upsert_points", new_callable=AsyncMock) as mock_upsert, \
             patch("app.modules.ingest.service._get_redis", return_value=mock_redis):

            mock_upsert.return_value = (5, 0)  # 5 inserted, 0 duplicates

            batch = TrackPointBatchIn(
                points=[self.make_point(12) for _ in range(5)]
            )

            result = await ingest_batch(mock_session, batch)

            assert result.inserted == 5
            assert result.duplicates == 0
            assert result.total == 5
            assert mock_redis.setex.call_count == 5
            assert mock_redis.publish.call_count == 5

    @pytest.mark.asyncio
    async def test_batch_some_duplicates(self, mock_session, mock_redis):
        """Часть точек дубликаты."""
        with patch("app.modules.ingest.service.upsert_points", new_callable=AsyncMock) as mock_upsert, \
             patch("app.modules.ingest.service._get_redis", return_value=mock_redis):

            mock_upsert.return_value = (3, 2)  # 3 inserted, 2 duplicates

            batch = TrackPointBatchIn(
                points=[self.make_point(12) for _ in range(5)]
            )

            result = await ingest_batch(mock_session, batch)

            assert result.inserted == 3
            assert result.duplicates == 2
            assert result.total == 5
            # Redis обновляется для всех точек пакета (последняя выигрывает)
            assert mock_redis.setex.call_count == 5
            assert mock_redis.publish.call_count == 5

    @pytest.mark.asyncio
    async def test_batch_repeat_no_duplicates_in_db(self, mock_session, mock_redis):
        """Повторный вызов того же пакета → все дубликаты, inserted=0."""
        with patch("app.modules.ingest.service.upsert_points", new_callable=AsyncMock) as mock_upsert, \
             patch("app.modules.ingest.service._get_redis", return_value=mock_redis):

            # Первый вызов - вставка
            mock_upsert.return_value = (3, 0)

            batch = TrackPointBatchIn(
                points=[self.make_point(12, recorded_at=datetime(2026, 12, 7, 12, 0, i, tzinfo=timezone.utc))
                        for i in range(3)]
            )
            await ingest_batch(mock_session, batch)

            # Второй вызов - те же точки (дубликаты)
            mock_upsert.return_value = (0, 3)

            result = await ingest_batch(mock_session, batch)

            assert result.inserted == 0
            assert result.duplicates == 3
            assert result.total == 3
            # Повторные точки не публикуются в live-канал
            assert mock_redis.publish.call_count == 3

    @pytest.mark.asyncio
    async def test_batch_future_timestamp_rejected(self, mock_session):
        """Точка с recorded_at в будущем → ошибка валидации."""
        future = datetime.now(timezone.utc) + timedelta(minutes=5)
        batch = TrackPointBatchIn(
            points=[self.make_point(12, recorded_at=future)]
        )

        with pytest.raises(ValueError, match="recorded_at в будущем"):
            await ingest_batch(mock_session, batch)

    @pytest.mark.asyncio
    async def test_batch_invalid_lat_lon_rejected(self, mock_session):
        """Неверные координаты → ошибка Pydantic."""
        with pytest.raises(Exception):  # Pydantic ValidationError
            TrackPointIn(courier_id=12, lat=100, lon=30.34, recorded_at=datetime.now(timezone.utc))

        with pytest.raises(Exception):
            TrackPointIn(courier_id=12, lat=59.93, lon=200, recorded_at=datetime.now(timezone.utc))


class TestRedisCache:
    """Тесты Redis кэша."""

    @pytest.fixture
    def mock_redis(self):
        m = AsyncMock(spec=redis.Redis)
        m.get = AsyncMock(return_value=None)
        m.setex = AsyncMock()
        m.publish = AsyncMock()
        m.aclose = AsyncMock()
        return m

    @pytest.mark.asyncio
    async def test_get_position_cache_hit(self, mock_redis):
        """Позиция найдена в Redis."""
        cached_data = {
            "lat": 59.93,
            "lon": 30.34,
            "recorded_at": "2026-12-07T12:00:00+00:00",
            "order_id": 1050,
        }
        mock_redis.get.return_value = json.dumps(cached_data)

        with patch("app.modules.ingest.service._get_redis", return_value=mock_redis):
            result = await get_latest_position_from_redis(12)

            assert result is not None
            assert result["lat"] == 59.93
            assert result["order_id"] == 1050

    @pytest.mark.asyncio
    async def test_get_position_cache_miss(self, mock_redis):
        """Позиции нет в Redis (или истёк TTL)."""
        mock_redis.get.return_value = None

        with patch("app.modules.ingest.service._get_redis", return_value=mock_redis):
            result = await get_latest_position_from_redis(12)

            assert result is None


class TestPerformance:
    """Тесты производительности (пакет 1000 точек)."""

    @pytest.fixture
    def mock_session(self):
        return AsyncMock(spec=AsyncSession)

    @pytest.fixture
    def mock_redis(self):
        m = AsyncMock(spec=redis.Redis)
        m.setex = AsyncMock()
        m.publish = AsyncMock()
        m.aclose = AsyncMock()
        return m

    def make_batch(self, count: int, base_time: datetime | None = None) -> TrackPointBatchIn:
        # Фиксированное время в прошлом для детерминированности
        base = base_time or datetime(2026, 12, 7, 12, 0, 0, tzinfo=timezone.utc)
        return TrackPointBatchIn(
            points=[
                TrackPointIn(
                    courier_id=12,
                    lat=59.93 + i * 0.0001,
                    lon=30.34 + i * 0.0001,
                    recorded_at=base + timedelta(seconds=i),
                )
                for i in range(count)
            ]
        )

    @pytest.mark.asyncio
    async def test_batch_1000_points_performance(self, mock_session, mock_redis):
        """Пакет 1000 точек обрабатывается за секунды (мок БД/Redis)."""
        with patch("app.modules.ingest.service.upsert_points", new_callable=AsyncMock) as mock_upsert, \
             patch("app.modules.ingest.service._get_redis", return_value=mock_redis):

            mock_upsert.return_value = (1000, 0)

            batch = self.make_batch(1000)

            import time
            start = time.time()
            result = await ingest_batch(mock_session, batch)
            elapsed = time.time() - start

            assert result.inserted == 1000
            assert result.duplicates == 0
            assert result.total == 1000
            # В моках должно отрабатывать очень быстро (< 0.5 сек)
            assert elapsed < 0.5