"""
Слой API модуля partners: партнёры и API-интеграция.
Заглушки для OpenAPI v0. Доступ по API-ключу (header X-API-Key).
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, status

from app.modules.orders.status_machine import OrderStatus
from app.modules.partners.schemas import (
    PartnerBatchCreateRequest,
    PartnerBatchCreateResponse,
    PartnerCancelRequest,
    PartnerOrderCreateRequest,
    PartnerOrderResponse,
    WarehouseUpdateRequest,
    WebhookUpdateRequest,
)

router = APIRouter(prefix="/v1/partners", tags=["partners"])


def require_api_key(x_api_key: str | None = Header(None, examples=["pk_test_abc123"])) -> str:
    """Заглушка проверки API-ключа. В реале — проверка по БД."""
    if not x_api_key:
        raise HTTPException(status_code=401, detail="Missing X-API-Key header")
    return x_api_key


@router.post(
    "/orders",
    response_model=PartnerOrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Создать заказ от партнёра",
)
def create_partner_order(
    req: PartnerOrderCreateRequest,
    api_key: str = Depends(require_api_key),
) -> PartnerOrderResponse:
    return PartnerOrderResponse(
        id=2050,
        external_id=req.external_id,
        status=OrderStatus.CREATED,
        created_at=datetime.now(timezone.utc),
    )


@router.post(
    "/orders/batch",
    response_model=PartnerBatchCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Пакетное создание заказов",
)
def batch_create_partner_orders(
    req: PartnerBatchCreateRequest,
    api_key: str = Depends(require_api_key),
) -> PartnerBatchCreateResponse:
    created = [
        PartnerOrderResponse(
            id=2050 + i,
            external_id=o.external_id,
            status=OrderStatus.CREATED,
            created_at=datetime.now(timezone.utc),
        )
        for i, o in enumerate(req.orders)
    ]
    return PartnerBatchCreateResponse(
        created=created,
        failed=[],
        total_created=len(created),
        total_failed=0,
    )


@router.post(
    "/orders/{order_id}/cancel",
    response_model=PartnerOrderResponse,
    summary="Отменить заказ (партнёром)",
)
def cancel_partner_order(
    order_id: int,
    req: PartnerCancelRequest,
    api_key: str = Depends(require_api_key),
) -> PartnerOrderResponse:
    return PartnerOrderResponse(
        id=order_id,
        external_id="SHOP-2050",
        status=OrderStatus.CANCELLED,
        created_at=datetime.now(timezone.utc),
    )


@router.put(
    "/webhook",
    summary="Обновить URL вебхука",
)
def update_webhook(
    req: WebhookUpdateRequest,
    api_key: str = Depends(require_api_key),
) -> dict:
    return {"status": "ok", "webhook_url": req.webhook_url}


@router.put(
    "/warehouse",
    summary="Обновить адрес склада по умолчанию",
)
def update_warehouse(
    req: WarehouseUpdateRequest,
    api_key: str = Depends(require_api_key),
) -> dict:
    return {
        "status": "ok",
        "warehouse_address": req.warehouse_address.model_dump(),
    }
