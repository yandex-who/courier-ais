from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class NotificationOut(BaseModel):
    """Уведомление для экрана приложения."""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., examples=[1])
    order_id: int = Field(..., examples=[1050])
    type: str = Field(..., examples=["courier_on_the_way"])
    text: str = Field(..., examples=["Заказ №1050: курьер в пути к вам."])
    created_at: datetime
    is_read: bool = Field(..., examples=[False])


class NotificationList(BaseModel):
    items: list[NotificationOut]
    unread_count: int = Field(..., examples=[3])


class ReadAllResult(BaseModel):
    marked: int = Field(..., examples=[3])
