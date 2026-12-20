"""Слой API внутренних ручек /internal/* модуля partners.

Ходит только внутри docker-сети (notify за конфигом вебхука партнёра).
Авторизации нет: защита — закрытая сеть; из OpenAPI роутер скрыт целиком
(`include_in_schema=False`), в core.json его нет, Nginx на /internal/*
отвечает 404.

Контракт согласован с потребителем (notify, webhooks/partner_client.py):

    GET /internal/partners/{partner_id}/webhook -> {"url": str|null, "secret": str}

- 200 и url=None — партнёр есть, но вебхук не настроен: notify молча
  пропускает доставку (не ретраи и не DLQ);
- 404 — только «партнёра нет» (notify трактует как отсутствие получателя);
- 200 с url без непустого секрета быть не может: легаси-строки без
  webhook_secret закрыты бэкфиллом миграции 0004 (перевыпуск секрета),
  поэтому «url есть, а секрета нет» не встречается.

webhook_secret хранится открытым текстом (его читает подписывающий notify
— HMAC-SHA256, X-Signature); api_key, в отличие от него, — только хэш.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_db_session
from app.modules.partners.repository import PartnerRepository

router = APIRouter(prefix="/internal/partners", tags=["internal"], include_in_schema=False)


class PartnerWebhookResponse(BaseModel):
    """Конфиг вебхука партнёра для notify (url может быть не задан)."""

    url: str | None
    secret: str | None


@router.get("/{partner_id}/webhook", response_model=PartnerWebhookResponse)
async def get_partner_webhook(
    partner_id: int,
    db: AsyncSession = Depends(get_db_session),
) -> PartnerWebhookResponse:
    """URL и секрет подписи вебхука партнёра (контракт notify).

    404 — партнёра нет. 200 с url=None — вебхук не настроен
    (notify пропускает доставку). Секрет отдаётся всегда при заданном url:
    строки без секрета закрыты бэкфиллом миграции 0004.
    """
    repo = PartnerRepository(db)
    partner = await repo.get_by_id(partner_id)
    if partner is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "partner_not_found", "message": "Partner not found"},
        )
    return PartnerWebhookResponse(url=partner.webhook_url, secret=partner.webhook_secret)
