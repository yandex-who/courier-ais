"""Клиент tracking для core (задача 10 плана): свежие координаты кандидатов.

Контракт внутренней ручки tracking (internal-api v0, скрыта из OpenAPI):

    GET {TRACKING_URL}/internal/positions/{courier_id}
    → 200 {"courier_id": 7, "lat": 59.9, "lon": 30.3,
           "recorded_at": "2026-12-07T12:00:00Z", "order_id": 15}
    → 404 — свежей точки нет (TTL Redis истёк)

Свежесть определяет сам tracking (TTL 60–120 c у `tracking:pos:{id}`),
поэтому «есть ответ 200» = «координаты свежие». 404 — нормальный путь
«курьер давно не передавал», а не ошибка.

Требование задачи 10: tracking недоступен → degraded-поле, а не 500.
Поэтому любая сетевая ошибка/не-200/кривой JSON ручки available не роняет:
курьер остаётся в списке с degraded=true, в лог уходит warning. Список
кандидатов без tracking остаётся рабочим — dispatch тогда выбирает только
по лимиту/смене (SelectCourier сам отфильтрует курьеров без координат,
получив их с флагом degraded: см. фильтр last_position_at is None).
"""
from __future__ import annotations

import logging
from datetime import datetime

import httpx

from common import config

log = logging.getLogger(__name__)


class TrackingPositions:
    """Проверка «есть ли свежее положение» у списка курьеров.

    Один AsyncClient на процесс: internal-ручка вызывается на каждый обход
    очереди автоназначения (каждые ~30 с), держать по клиенту на запрос
    расточительно. Клиент закрывается в lifespan приложения (close_positions).
    """

    TIMEOUT = 2.0

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = TIMEOUT,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base = (base_url or config.TRACKING_URL).rstrip("/")
        self.timeout = timeout
        self._client = client

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.timeout)
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def has_position(self, courier_id: int) -> bool:
        """True — tracking отдал свежую точку курьера; False — нет/ошибка.

        Ошибки не бросаются наружу: degraded — штатный режим ручки
        available, единственное последствие — курьер без свежих координат
        (dispatch его не выберет, SelectCourier требует last_position_at).
        """
        client = await self._get_client()
        try:
            response = await client.get(
                f"{self.base}/internal/positions/{courier_id}"
            )
        except httpx.HTTPError as exc:
            log.warning(
                "tracking position of courier %s unavailable: %s",
                courier_id,
                type(exc).__name__,
            )
            return False

        if response.status_code == 404:
            return False  # свежей точки нет — штатно

        if response.status_code != 200:
            log.warning(
                "tracking position of courier %s: HTTP %s",
                courier_id,
                response.status_code,
            )
            return False

        try:
            data = response.json()
            datetime.fromisoformat(data["recorded_at"])
        except (ValueError, KeyError, TypeError) as exc:
            log.warning(
                "tracking position of courier %s: ответ не по контракту (%s)",
                courier_id,
                exc,
            )
            return False
        return True


_positions: TrackingPositions | None = None


def get_positions() -> TrackingPositions:
    """FastAPI-зависимость: один клиент tracking на процесс.

    Как и геокодер (orders/geocoder.py), подменяется в тестах через
    app.dependency_overrides[get_positions] — без сети.
    """
    global _positions
    if _positions is None:
        _positions = TrackingPositions()
    return _positions


async def close_positions() -> None:
    """Закрыть HTTP-клиент tracking на shutdown приложения (lifespan)."""
    global _positions
    if _positions is not None:
        await _positions.close()
        _positions = None
