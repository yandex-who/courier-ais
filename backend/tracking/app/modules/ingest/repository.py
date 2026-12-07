from __future__ import annotations

from typing import Annotated

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import TrackPoint


async def upsert_points(
    session: AsyncSession,
    points: list[dict],
) -> tuple[int, int]:
    if not points:
        return 0, 0

    stmt = pg_insert(TrackPoint).values(points)
    # ON CONFLICT DO NOTHING по первичному ключу (courier_id, recorded_at)
    stmt = stmt.on_conflict_do_nothing(
        index_elements=["courier_id", "recorded_at"],
    ).returning(TrackPoint.courier_id)

    result = await session.execute(stmt)
    inserted_rows = result.scalars().all()
    inserted = len(inserted_rows)
    duplicates = len(points) - inserted

    return inserted, duplicates


async def get_latest_position(
    session: AsyncSession,
    courier_id: int,
) -> TrackPoint | None:
    result = await session.execute(
        select(TrackPoint)
        .where(TrackPoint.courier_id == courier_id)
        .order_by(TrackPoint.recorded_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()
