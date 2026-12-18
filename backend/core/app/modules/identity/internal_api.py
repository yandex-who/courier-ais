"""Слой API внутренних ручек /internal/* модуля identity (соглашение internal-api v0).

Ходят только внутри docker-сети (notify — за email/device_token для push и
почтовых уведомлений). Авторизации нет: защита — закрытая сеть; из OpenAPI
роутер скрыт целиком (`include_in_schema=False`), в core.json его нет,
Nginx на /internal/* отвечает 404.

Контракт (требования notify, v0):
    GET /internal/users/{user_id}/contacts
    200 {"email": "user@example.com", "device_token": null}
    404 — пользователь не найден.

email и device_token могут быть null (device_token пока негде хранить —
колонки нет, отдаём null; когда появится, значение начнёт течь без
изменения контракта). user_id — core.users.id.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_db_session
from app.modules.identity.schemas import UserContactsResponse

router = APIRouter(prefix="/internal", tags=["internal"], include_in_schema=False)


@router.get(
    "/users/{user_id}/contacts",
    response_model=UserContactsResponse,
    summary="Контакты пользователя (notify)",
)
async def user_contacts(
    user_id: int,
    db: AsyncSession = Depends(get_db_session),
) -> UserContactsResponse:
    """Email и push-токен пользователя для уведомлений.

    Прямой доступ к данным без JWT: ручка внутренняя, вызывают notify
    при обработке событий (courier_user_id/client_id из снимков заказа).
    """
    from app.modules.identity.repository import UserRepository

    repo = UserRepository(db)
    user = await repo.get_user_by_id(user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    return UserContactsResponse(
        email=user.email,
        device_token=None,  # push-токен появится позже; null — штатно для notify
    )
