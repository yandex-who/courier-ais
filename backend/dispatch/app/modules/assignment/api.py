from fastapi import APIRouter, HTTPException, Request

from app.modules.assignment.gateways import GatewayUnavailable
from app.modules.assignment.schemas import (
    SelectCourierRequest,
    SelectCourierResponse,
)
from app.modules.assignment.service import select_courier_for_order


router = APIRouter(
    prefix="/internal/assignment",
    tags=["assignment"],
)


@router.post(
    "/select",
    response_model=SelectCourierResponse,
    include_in_schema=False,
)
async def select_courier_endpoint(
    request: SelectCourierRequest,
    http_request: Request,
) -> SelectCourierResponse:
    runtime = getattr(http_request.app.state, "runtime", None)
    if runtime is None:
        raise HTTPException(503, "runtime is not started")

    try:
        return await select_courier_for_order(
            request=request,
            core=runtime.core,
            tracking=runtime.tracking,
        )
    except GatewayUnavailable as exc:
        # Core или tracking недоступны: решение о назначении принять нельзя.
        raise HTTPException(503, f"assignment data unavailable: {exc}") from exc
