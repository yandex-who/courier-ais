"""Публичный API приёма геопозиции для приложения курьера.

Публичные ручки идут через Nginx и требуют JWT курьера; `courier_id`
всегда берётся из токена, а не из тела запроса.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from common.auth_deps import make_auth
from common.config import JWT_ALGORITHM, JWT_SECRET
from common.enums import Role
from common.security import TokenData

from app.db.session import get_session
from app.modules.ingest.schemas import (
    TrackPointBatchIn,
    TrackPointBatchPublicIn,
    TrackPointBatchResult,
    TrackPointIn,
    TrackPointIngestResult,
    TrackPointPublicIn,
)
from app.modules.ingest.service import ingest_batch, ingest_point

router = APIRouter(prefix="/v1/tracking", tags=["tracking"])

_, require_roles = make_auth(JWT_SECRET, JWT_ALGORITHM)
require_courier = require_roles(Role.COURIER)


def _to_internal(point: TrackPointPublicIn, courier_id: int) -> TrackPointIn:
    return TrackPointIn(courier_id=courier_id, **point.model_dump())


@router.post(
    "/points",
    response_model=TrackPointIngestResult,
    status_code=status.HTTP_201_CREATED,
    summary="Передать одну точку геопозиции",
    description=(
        "Курьер передаёт свою точку. courier_id берётся из JWT; "
        "передавать его в теле нельзя. Дубликат по (courier_id, recorded_at) игнорируется."
    ),
)
async def ingest_my_point(
    point: TrackPointPublicIn,
    user: TokenData = Depends(require_courier),
    session: AsyncSession = Depends(get_session),
) -> TrackPointIngestResult:
    internal = _to_internal(point, user.user_id)
    try:
        inserted = await ingest_point(session, internal)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    return TrackPointIngestResult(
        inserted=inserted,
        courier_id=user.user_id,
        recorded_at=internal.recorded_at,
    )


@router.post(
    "/points/batch",
    response_model=TrackPointBatchResult,
    status_code=status.HTTP_201_CREATED,
    summary="Передать пакет точек геопозиции (до 1000)",
    description=(
        "Пакет от курьера. courier_id берётся из JWT и применяется ко всем точкам; "
        "передавать его в теле нельзя. Дубликаты по (courier_id, recorded_at) не вставляются."
    ),
)
async def ingest_my_points_batch(
    batch: TrackPointBatchPublicIn,
    user: TokenData = Depends(require_courier),
    session: AsyncSession = Depends(get_session),
) -> TrackPointBatchResult:
    internal = TrackPointBatchIn(
        points=[_to_internal(point, user.user_id) for point in batch.points]
    )
    try:
        return await ingest_batch(session, internal)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
