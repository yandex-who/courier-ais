"""
Pydantic-схемы модуля partners (M4: задачи 14–15).

Address берём из common.event_models, OrderStatus — из common.enums;
Parcel/Recipient — из модуля orders (один контракт на весь сервис).
ID — int.

Формат ключа: `pk_test_<32 hex>` / `pk_live_<32 hex>` (security.py).
Ключ и секрет вебхука показываются партнёру РОВНО один раз — при
регистрации и перевыпуске; в БД только хэш ключа.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from common.enums import OrderStatus
from common.event_models import Address
from app.modules.orders.schemas import Parcel, Recipient

# Число заказов в батче (задача 15: «до 50, >50 → 422»).
BATCH_MAX_SIZE = 50


class PartnerAddressInput(BaseModel):
    """Адрес в партнёрском заказе: как AddressInput клиента — текст
    обязателен, координаты опциональны (их доберёт геокодер; в БД и
    событиях лежит Address из common.event_models с lat/lon)."""
    text: str = Field(..., min_length=1, max_length=200, examples=["Лиговский пр., д. 50"])
    lat: Optional[float] = Field(None, ge=-90, le=90, examples=[59.92])
    lon: Optional[float] = Field(None, ge=-180, le=180, examples=[30.36])
    extra: Optional[str] = Field(None, max_length=100, examples=["склад 2"])

    @model_validator(mode="after")
    def _validate_coordinates(self) -> "PartnerAddressInput":
        if (self.lat is None) != (self.lon is None):
            raise ValueError("lat и lon передаются только вместе")
        return self


# =====================================================================
# Регистрация и ключи
# =====================================================================

class PartnerRegisterRequest(BaseModel):
    """Регистрация партнёра: заявка на модерацию + тестовый ключ.

    Создаёт партнёра в status='pending' с тестовым ключом pk_test_*
    (задача 14). После approve админом доступен перевыпуск на рабочий
    ключ pk_live_* (POST /v1/partners/key/reissue) — тестовый ключ при
    этом умирает.
    """
    name: str = Field(..., min_length=2, max_length=200, examples=["Магазин «Ромашка»"])
    webhook_url: Optional[str] = Field(
        None, max_length=500, examples=["https://shop.example.com/webhooks/delivery"]
    )

    @field_validator("webhook_url")
    @classmethod
    def _webhook_https(cls, v: str | None) -> str | None:
        # Задача 15: webhook-url — только https. Пустая строка = «не задан».
        if v is None or v == "":
            return None
        if not v.startswith("https://"):
            raise ValueError("webhook_url must be an https:// URL")
        return v


class PartnerKeyResponse(BaseModel):
    """Выдача ключа: показывается РОВНО один раз — сейчас и скопировать.

    api_key — сам ключ (в БД останется только хэш); webhook_secret —
    секрет подписи исходящих вебхуков (X-Signature: HMAC-SHA256
    сырое тело, секрет; шлёт notify). Оба значения не запрашиваются
    повторно из API: утерянный ключ — перевыпуск.
    """
    partner_id: int = Field(..., examples=[5])
    name: str = Field(..., examples=["Магазин «Ромашка»"])
    status: str = Field(..., examples=["pending", "active"])
    api_key: str = Field(..., examples=["pk_test_0123456789abcdef0123456789abcdef"])
    webhook_secret: str = Field(
        ...,
        examples=["3f44c9b58c6f1e0d1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f7081"],
    )


class ReissueKeyResponse(PartnerKeyResponse):
    """Перевыпуск ключа (задача 15): новый ключ + тот же тип, старый умирает.

    Формат не расширяет PartnerKeyResponse — отдельный класс для ясности
    в OpenAPI (у админ-web/партнёра одинаковый контракт выдачи).
    """


class PartnerWebhookUpdateResponse(BaseModel):
    """Подтверждение обновления URL вебхука (PUT /v1/partners/webhook).

    Ревью PR: раньше ручка отвечала PartnerKeyResponse с фиктивными
    строками «(unchanged — shown once at issue)» вместо ключа/секрета.
    Ключ и секрет показываются РОВНО один раз (register/reissue) — здесь
    их нет вообще: только кто, в каком статусе и куда теперь шлёт notify.
    """

    partner_id: int = Field(..., examples=[5])
    name: str = Field(..., examples=["Магазин «Ромашка»"])
    status: str = Field(..., examples=["active"])
    webhook_url: str | None = Field(
        None, examples=["https://shop.example.com/webhooks/delivery"]
    )


# =====================================================================
# Создание заказов партнёром (задача 14)
# =====================================================================

class PartnerOrderCreateRequest(BaseModel):
    """Создание одного заказа от партнёра через API.

    Идемпотентность — по (partner_id, external_id): повторный запрос
    с тем же external_id возвращает СОЗДАННЫЙ РАНЕЕ заказ (200, не 201),
    дубля не создаёт. Тестовый ключ (pk_test_*) даёт is_test=true — такие
    заказы не назначаются курьерам и не попадают в отчёты (НЭ8).
    """
    external_id: str = Field(..., min_length=1, max_length=100, examples=["SHOP-2050"])
    pickup: PartnerAddressInput
    dropoff: PartnerAddressInput
    parcel: Parcel
    recipient: Recipient
    comment: Optional[str] = Field(None, max_length=1000, examples=["Осторожно, стекло"])
    is_test: bool = Field(False, examples=[False])


class PartnerBatchCreateRequest(BaseModel):
    """Пакетное создание заказов от партнёра (задача 15).

    До 50 заказов (BATCH_MAX_SIZE); 51-й и дальше — 422 целиком (батч не
    режется автоматически: партнёр делит сам, построчный результат с
    частичным успехом — внутри допустимого размера).
    """
    orders: list[PartnerOrderCreateRequest] = Field(
        ..., min_length=1, max_length=BATCH_MAX_SIZE
    )


class PartnerOrderResponse(BaseModel):
    """Ответ на создание/отмену заказа партнёром и строка батча."""
    id: int = Field(..., examples=[2050])
    external_id: str = Field(..., examples=["SHOP-2050"])
    status: OrderStatus = Field(..., examples=[OrderStatus.CREATED])
    is_test: bool = Field(False, examples=[False])
    created_at: datetime


class PartnerBatchCreateResponse(BaseModel):
    """Ответ на пакетное создание: построчный результат.

    created — созданные (и идемпотентные повторы external_id); failed —
    строки с external_id и причиной отказа (геокодер/валидация),
    частичный успех допустим. Дубли external_id внутри одного батча —
    в failed с duplicate_in_batch: партнёр должен видеть конфликт,
    а не получить два заказа.
    """
    created: list[PartnerOrderResponse]
    failed: list[dict] = Field(default_factory=list, examples=[[]])
    total_created: int = Field(..., ge=0, examples=[1])
    total_failed: int = Field(0, ge=0, examples=[0])


# =====================================================================
# Статус и отмена
# =====================================================================

class PartnerCancelRequest(BaseModel):
    """Отмена заказа партнёром: причина обязательна (как у клиента)."""
    reason: str = Field(..., min_length=1, max_length=500, examples=["Отмена клиентом магазина"])


class PartnerOrdersListResponse(BaseModel):
    """Список заказов партнёра (свои — по partner_id, только свои)."""
    items: list[PartnerOrderResponse]
    total: int = Field(0, ge=0, examples=[10])


class PartnerStatusResponse(BaseModel):
    """Статус заказа партнёра по external_id."""
    id: int = Field(..., examples=[2050])
    external_id: str = Field(..., examples=["SHOP-2050"])
    status: OrderStatus = Field(..., examples=[OrderStatus.IN_TRANSIT])
    is_test: bool = Field(False, examples=[False])
    created_at: datetime


# =====================================================================
# Настройки партнёра (задача 15: вебхук и склад)
# =====================================================================

class WebhookUpdateRequest(BaseModel):
    """Обновление URL вебхука: только https (как при регистрации)."""
    webhook_url: str = Field(..., max_length=500, examples=["https://shop.example.com/webhooks/delivery"])

    @field_validator("webhook_url")
    @classmethod
    def _webhook_https(cls, v: str) -> str:
        if not v.startswith("https://"):
            raise ValueError("webhook_url must be an https:// URL")
        return v


class WarehouseUpdateRequest(BaseModel):
    """Обновление адреса склада по умолчанию (Address из common.event_models).

    Склад — адрес забора «по умолчанию»: подставляется партнёрской ИС
    в pickup, если конкретный заказ не задает свой адрес забора.
    Хранится в partners.default_warehouse для UI/справки.
    """
    warehouse: Address
