from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

import httpx

from common import config
from common.event_models import OrderSnapshot

log = logging.getLogger(__name__)


class GatewayUnavailable(Exception):
    """Сервис не ответил или ответил ошибкой сервера (5xx), либо ответ непохож на контракт."""


@dataclass(frozen=True)
class CoreCourier:
    courier_id: int
    shift_status: str
    active_orders: int
    max_active_orders: int


@dataclass(frozen=True)
class CourierPosition:
    courier_id: int
    lat: float
    lon: float
    recorded_at: datetime


class AssignResult(StrEnum):
    OK = "ok"
    CONFLICT = "conflict"      # 409: заказ уже не «Создан» (назначил админ или другой экземпляр)
    NOT_FOUND = "not_found"    # 404
    REJECTED = "rejected"      # прочие 4xx: повторять бесполезно


class CoreGateway:
    def __init__(self, client: httpx.AsyncClient, base_url: str | None = None) -> None:
        self.client = client
        self.base = (base_url or config.CORE_URL).rstrip("/")

    async def _request(self, method: str, path: str, **kw) -> httpx.Response:
        try:
            response = await self.client.request(method, self.base + path, **kw)
        except httpx.HTTPError as exc:
            raise GatewayUnavailable(f"core {path}: {type(exc).__name__}") from exc
        if response.status_code >= 500:
            raise GatewayUnavailable(f"core {path}: HTTP {response.status_code}")
        return response

    async def available_couriers(self) -> list[CoreCourier]:
        response = await self._request("GET", "/internal/couriers/available")
        if response.status_code != 200:
            raise GatewayUnavailable(f"core couriers/available: HTTP {response.status_code}")
        try:
            return [
                CoreCourier(int(i["courier_id"]), str(i["shift_status"]), int(i["active_orders"]), int(i["max_active_orders"]))
                for i in response.json()
            ]
        except (KeyError, TypeError, ValueError) as exc:
            raise GatewayUnavailable("core couriers/available: ответ не по контракту") from exc

    async def pending_orders(self, limit: int = 50) -> list[OrderSnapshot]:
        response = await self._request("GET", "/internal/orders/pending", params={"limit": limit})
        return self._snapshots(response, "orders/pending")

    async def active_orders(self, courier_id: int) -> list[OrderSnapshot]:
        # Активные заказы курьера: «Назначен», «Забран», «В пути»
        response = await self._request("GET", f"/internal/couriers/{courier_id}/orders/active")
        return self._snapshots(response, "couriers/{id}/orders/active")

    @staticmethod
    def _snapshots(response: httpx.Response, what: str) -> list[OrderSnapshot]:
        if response.status_code != 200:
            raise GatewayUnavailable(f"core {what}: HTTP {response.status_code}")
        try:
            return [OrderSnapshot.model_validate(item) for item in response.json()]
        except Exception as exc:  # ValidationError, ValueError, TypeError
            raise GatewayUnavailable(f"core {what}: ответ не по контракту") from exc

    async def assign(self, order_id: int, courier_id: int) -> AssignResult:
        response = await self._request(
            "POST", f"/internal/orders/{order_id}/assign", json={"courier_id": courier_id, "initiator": "system"}
        )
        if response.status_code == 200:
            return AssignResult.OK
        if response.status_code == 409:
            return AssignResult.CONFLICT
        if response.status_code == 404:
            return AssignResult.NOT_FOUND
        return AssignResult.REJECTED


class TrackingGateway:
    """Положения курьеров берём у tracking (его Redis принадлежит ему)."""

    def __init__(self, client: httpx.AsyncClient, base_url: str | None = None, concurrency: int = 10) -> None:
        self.client = client
        self.base = (base_url or config.TRACKING_URL).rstrip("/")
        self.concurrency = concurrency

    async def position(self, courier_id: int) -> CourierPosition | None:
        try:
            response = await self.client.get(f"{self.base}/internal/positions/{courier_id}")
        except httpx.HTTPError as exc:
            raise GatewayUnavailable(f"tracking positions: {type(exc).__name__}") from exc
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise GatewayUnavailable(f"tracking positions: HTTP {response.status_code}")
        try:
            data = response.json()
            return CourierPosition(courier_id, float(data["lat"]), float(data["lon"]), datetime.fromisoformat(data["recorded_at"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise GatewayUnavailable("tracking positions: ответ не по контракту") from exc

    async def positions(self, courier_ids: list[int]) -> dict[int, CourierPosition]:
        if not courier_ids:
            return {}
        semaphore = asyncio.Semaphore(self.concurrency)

        async def one(courier_id: int):
            async with semaphore:
                try:
                    return await self.position(courier_id)
                except GatewayUnavailable as exc:
                    log.warning("position of courier %s unavailable: %s", courier_id, exc)
                    return exc

        results = await asyncio.gather(*(one(cid) for cid in courier_ids))
        failures = sum(isinstance(r, GatewayUnavailable) for r in results)
        if failures == len(courier_ids):
            raise GatewayUnavailable("tracking: положения недоступны")
        return {r.courier_id: r for r in results if isinstance(r, CourierPosition)}
