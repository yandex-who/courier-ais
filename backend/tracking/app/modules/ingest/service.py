from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import redis.asyncio as redis
from sqlalchemy.ext.asyncio import AsyncSession

from common.config import REDIS_URL
from common.constants import MAX_CLOCK_SKEW_SECONDS

from app.modules.ingest.repository import upsert_points
from app.modules.ingest.schemas import TrackPointIn, TrackPointBatchIn, TrackPointBatchResult


POSITION_TTL_SECONDS = 120


async def _get_redis() -> redis.Redis:
    return redis.from_url(REDIS_URL, decode_responses=True)


def _position_key(courier_id: int) -> str:
    return f"tracking:pos:{courier_id}"


def _live_channel(courier_id: int) -> str:
    return f"tracking:live:{courier_id}"


def _validate_point(point: TrackPointIn, now: datetime) -> None:
    # recorded_at не в будущем (с допуском на дрифт часов)
    if point.recorded_at > now + timedelta(seconds=MAX_CLOCK_SKEW_SECONDS):
        raise ValueError(f"recorded_at в будущем: {point.recorded_at.isoformat()}")


async def ingest_point(
    session: AsyncSession,
    point: TrackPointIn,
) -> bool:
    now = datetime.now(timezone.utc)
    _validate_point(point, now)

    inserted, _ = await upsert_points(
        session=session,
        points=[point.model_dump()],
    )
    await session.commit()

    if inserted:
        await _update_redis_cache(point.courier_id, point)

    return inserted > 0


async def ingest_batch(
    session: AsyncSession,
    batch: TrackPointBatchIn,
) -> TrackPointBatchResult:
    now = datetime.now(timezone.utc)

    for point in batch.points:
        _validate_point(point, now)

    points_data = [p.model_dump() for p in batch.points]

    inserted, duplicates = await upsert_points(
        session=session,
        points=points_data,
    )
    await session.commit()

    if inserted > 0:
        for point in batch.points:
            await _update_redis_cache(point.courier_id, point)

    return TrackPointBatchResult(
        inserted=inserted,
        duplicates=duplicates,
        total=len(batch.points),
    )


async def _update_redis_cache(courier_id: int, point: TrackPointIn) -> None:
    r = await _get_redis()
    try:
        key = _position_key(courier_id)
        value = {
            "lat": point.lat,
            "lon": point.lon,
            "recorded_at": point.recorded_at.isoformat(),
            "order_id": point.order_id,
        }
        # Redis хранит строку; читаем её обратно через json.loads().
        payload = json.dumps(value)
        await r.setex(key, POSITION_TTL_SECONDS, payload)
        await r.publish(_live_channel(courier_id), payload)
    finally:
        await r.aclose()


async def get_latest_position_from_redis(courier_id: int) -> dict | None:
    r = await _get_redis()
    try:
        key = _position_key(courier_id)
        data = await r.get(key)
        if data:
            return json.loads(data)
        return None
    finally:
        await r.aclose()
