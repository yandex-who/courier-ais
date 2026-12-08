from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import delete, insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Route, Stop


async def save_route(route: Route, session: AsyncSession) -> Route:
    values = {
        "courier_id": route.courier_id,
        "distance_km": route.distance_km,
        "duration_min": route.duration_min,
        "degraded": route.degraded,
        "built_at": route.built_at or datetime.now(timezone.utc),
    }

    stmt = (
        pg_insert(Route)
        .values(**values)
        .on_conflict_do_update(
            index_elements=[Route.courier_id],
            set_={key: value for key, value in values.items() if key != "courier_id"},
        )
        .returning(Route.id)
    )
    route_id = (await session.execute(stmt)).scalar_one()

    # Остановки маршрута заменяем целиком.
    await session.execute(delete(Stop).where(Stop.route_id == route_id))

    stop_rows = [
        {
            "route_id": route_id,
            "order_id": stop.order_id,
            "stop_type": stop.stop_type,
            "seq": stop.seq,
            "address_text": stop.address_text,
            "lat": stop.lat,
            "lon": stop.lon,
            "planned_at": stop.planned_at,
        }
        for stop in route.stops
    ]
    if stop_rows:
        await session.execute(insert(Stop), stop_rows)

    route.id = route_id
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
