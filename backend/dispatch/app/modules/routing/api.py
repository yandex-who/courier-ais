from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.modules.routing.schemas import (
    GeocodeRequest,
    GeocodeResponse,
    RouteBuildRequest,
    RouteResponse,
)
from app.modules.routing.service import (
    geocode_address,
    save_route,
    get_route_response,
)

router = APIRouter(prefix="/internal/routing", tags=["routing"])


@router.post(
    "/geocode",
    response_model=GeocodeResponse,
    summary="Геокодировать адрес",
    include_in_schema=False,
)
async def geocode_endpoint(req: GeocodeRequest) -> GeocodeResponse:
    point = await geocode_address(req.address)

    return GeocodeResponse(
        found=point.found,
        lat=point.lat,
        lon=point.lon,
        source=point.source,
        degraded=point.degraded,
    )


@router.post(
    "/build",
    response_model=RouteResponse,
    summary="Построить маршрут курьера",
    include_in_schema=False,
)
async def build_route_endpoint(
    req: RouteBuildRequest,
    session: AsyncSession = Depends(get_session),
) -> RouteResponse:
    return await save_route(req, session)


@router.get(
    "/{courier_id}",
    response_model=RouteResponse,
    summary="Получить текущий маршрут курьера",
    include_in_schema=False,
)
async def get_route_endpoint(
    courier_id: int,
    session: AsyncSession = Depends(get_session),
) -> RouteResponse:
    route = await get_route_response(courier_id, session)

    if route is None:
        raise HTTPException(status_code=404, detail="Route not found")

    return route
