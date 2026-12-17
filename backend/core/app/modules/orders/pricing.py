"""Расчёт стоимости заказа (M3): база + за км × коэффициент размера.

Чистая функция без БД и побочных эффектов — детерминирована по входам.
Тарифы берёт из app.config (env: ORDER_PRICE_BASE_RUB, ORDER_PRICE_PER_KM_RUB,
ORDER_SIZE_COEF_S/M/L); цена нигде не хранится и вычисляется на лету —
в карточке заказа, списке, ответе создания и расчётном эндпойнте /quote.

Правила расчёта:
    расстояние  — по прямой (гаверсинус, common.geo) между точками забора
                  и доставки: у клиента и так есть координаты с карты;
    тарификация — каждый начавшийся километр (ceil): «за км» из плана работ;
    размер      — коэффициент S/M/L (поле parcel.size, дефолт M);
    округление  — до копеек (round 2), чтобы сумма не «прыгала» на дробях.
"""
from __future__ import annotations

from math import ceil
from typing import Literal

from pydantic import BaseModel, Field

from common.event_models import Address
from common.geo import haversine_km, fallback_eta_minutes

from app.config import PRICE_SETTINGS

# Допустимые размеры посылки (мобильная форма: селектор S/M/L, АК-8).
ParcelSize = Literal["S", "M", "L"]

# Коэффициенты размера из конфига, ключи — буквы S/M/L.
_SIZE_COEFFICIENTS: dict[str, float] = {
    "S": PRICE_SETTINGS.size_coef_s,
    "M": PRICE_SETTINGS.size_coef_m,
    "L": PRICE_SETTINGS.size_coef_l,
}


class CalculatedPrice(BaseModel):
    """Результат расчёта: цена, расстояние и оценка времени в пути.

    eta_minutes — запасной расчёт по прямой (common.geo.fallback_eta_minutes):
    точный ETA присылает dispatch событием order.eta_changed, здесь только
    предпросмотр для формы нового заказа.
    """

    price_rub: float = Field(..., ge=0, examples=[259.0])
    distance_km: float = Field(..., ge=0, examples=[3.2])
    eta_minutes: int = Field(..., ge=1, examples=[10])


def size_coefficient(size: str) -> float:
    """Коэффициент размера посылки. Неизвестный размер — ошибка схемы."""
    coef = _SIZE_COEFFICIENTS.get(size)
    if coef is None:
        raise ValueError(f"unknown parcel size {size!r}, expected S/M/L")
    return coef


def calculate_price(pickup: Address, dropoff: Address, size: str) -> CalculatedPrice:
    """Стоимость доставки: база + за каждый начавшийся км × коэф. размера."""
    distance_km = haversine_km(pickup.lat, pickup.lon, dropoff.lat, dropoff.lon)
    billable_km = ceil(distance_km)
    price_rub = round(
        PRICE_SETTINGS.base_rub
        + PRICE_SETTINGS.per_km_rub * billable_km * size_coefficient(size),
        2,
    )
    return CalculatedPrice(
        price_rub=price_rub,
        distance_km=round(distance_km, 2),
        eta_minutes=fallback_eta_minutes(distance_km),
    )
