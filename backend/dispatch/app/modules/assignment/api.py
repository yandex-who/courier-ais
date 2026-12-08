from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session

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
    session: AsyncSession = Depends(get_session),
) -> SelectCourierResponse:
    return await select_courier_for_order(
        request=request,
        session=session,
    )
