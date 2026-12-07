from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.modules.ingest.schemas import (
    TrackPointIn,
    TrackPointBatchIn,
    TrackPointBatchResult,
)
from app.modules.ingest.service import (
    ingest_point,
    ingest_batch,
    get_latest_position_from_redis,
)

router = APIRouter(prefix="/internal/positions", tags=["ingest"])


@router.post(
    "",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    summary="Принять одну точку трекинга",
    description="Идемпотентно: дубликат по (courier_id, recorded_at) игнорируется (201).",
    include_in_schema=False,
)
async def ingest_single_point(
    point: TrackPointIn,
    session: AsyncSession = Depends(get_session),
) -> dict:
    try:
        inserted = await ingest_point(session, point)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return {
        "inserted": inserted,
        "courier_id": point.courier_id,
        "recorded_at": point.recorded_at.isoformat(),
    }


@router.post(
    "/batch",
    response_model=TrackPointBatchResult,
    status_code=status.HTTP_201_CREATED,
    summary="Принять пакет точек трекинга (до 1000)",
    description="Идемпотентно: дубликаты по (courier_id, recorded_at) не вставляются.",
    include_in_schema=False,
)
async def ingest_batch_points(
    batch: TrackPointBatchIn,
    session: AsyncSession = Depends(get_session),
) -> TrackPointBatchResult:
    try:
        return await ingest_batch(session, batch)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


@router.get(
    "/{courier_id}",
    response_model=dict,
    summary="Получить последнюю позицию курьера из Redis",
    description="Возвращает кэшированную позицию (TTL 120с). 404 если нет данных или TTL истёк.",
    include_in_schema=False,
)
async def get_latest_position(courier_id: int) -> dict:
    position = await get_latest_position_from_redis(courier_id)
    if position is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Position not found or expired",
        )
    return position
