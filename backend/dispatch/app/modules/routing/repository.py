from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.base import Base
from app.models import Route, Stop


async def save_route(route: Route, session: AsyncSession) -> Route:
    # Ищем существующий маршрут курьера
    existing = await session.execute(
        select(Route)
        .where(Route.courier_id == route.courier_id)
        .options(selectinload(Route.stops))
    )
    existing_route = existing.scalar_one_or_none()

    if existing_route:
        existing_route.distance_km = route.distance_km
        existing_route.duration_min = route.duration_min
        existing_route.degraded = route.degraded
        existing_route.built_at = route.built_at

        existing_route.stops.clear()

        for stop in route.stops:
            existing_route.stops.append(stop)
        route = existing_route
    else:
        session.add(route)

    await session.flush()
    return route


async def get_route(courier_id: int, session: AsyncSession) -> Optional[Route]:
    """Получает актуальный маршрут курьера со stops."""
    result = await session.execute(
        select(Route)
        .where(Route.courier_id == courier_id)
        .options(selectinload(Route.stops))
    )
    return result.scalar_one_or_none()


async def delete_route(courier_id: int, session: AsyncSession) -> bool:
    result = await session.execute(
        select(Route).where(Route.courier_id == courier_id)
    )
    route = result.scalar_one_or_none()
    if route:
        await session.delete(route)
        return True
    return False
