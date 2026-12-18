from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from common import config
from common.auth_deps import make_auth
from common.security import TokenData

from .repository import NotificationRepository
from .schemas import NotificationList, NotificationOut, ReadAllResult

router = APIRouter(prefix="/v1/notifications", tags=["notifications"])

current_user, _ = make_auth(config.require_jwt_secret(), config.JWT_ALGORITHM)
repository = NotificationRepository()


def get_repository() -> NotificationRepository:
    return repository


@router.get("", response_model=NotificationList, summary="Мои уведомления")
async def list_notifications(
    unread: bool = Query(False, description="Только непрочитанные"),
    limit: int = Query(30, ge=1, le=100),
    before_id: int | None = Query(None, description="Постраничная загрузка: вернуть записи с id меньше этого"),
    user: TokenData = Depends(current_user),
    session: AsyncSession = Depends(get_session),
    repo: NotificationRepository = Depends(get_repository),
) -> NotificationList:
    items, unread_count = await repo.feed(session, user.user_id, unread_only=unread, limit=limit, before_id=before_id)
    return NotificationList(items=[NotificationOut.model_validate(i) for i in items], unread_count=unread_count)


@router.post("/{notification_id}/read", status_code=204, summary="Отметить прочитанным")
async def mark_read(
    notification_id: int,
    user: TokenData = Depends(current_user),
    session: AsyncSession = Depends(get_session),
    repo: NotificationRepository = Depends(get_repository),
) -> None:
    if not await repo.mark_read(session, user.user_id, notification_id):
        raise HTTPException(status_code=404, detail="Уведомление не найдено")
    await session.commit()


@router.post("/read-all", response_model=ReadAllResult, summary="Отметить все прочитанными")
async def mark_all_read(
    user: TokenData = Depends(current_user),
    session: AsyncSession = Depends(get_session),
    repo: NotificationRepository = Depends(get_repository),
) -> ReadAllResult:
    marked = await repo.mark_all_read(session, user.user_id)
    await session.commit()
    return ReadAllResult(marked=marked)
