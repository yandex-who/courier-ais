from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime, timezone
from typing import Any, Protocol

from common.event_models import EventEnvelope, OrderEtaChanged, OrderSnapshot

from app.modules.assignment.gateways import CoreGateway, GatewayUnavailable, TrackingGateway

from .planner import estimate_arrivals, plan_stops, should_publish_eta

log = logging.getLogger(__name__)


class EtaMemory(Protocol):
    async def get(self, order_id: int) -> datetime | None: ...
    async def set(self, order_id: int, eta: datetime) -> None: ...


class RedisEtaMemory:
    # последнее ОТПРАВЛЕННОЕ ожидаемое время
    def __init__(self, redis_client: Any, ttl_seconds: int = 86_400) -> None:
        self.redis = redis_client  # redis.asyncio.Redis с decode_responses=True
        self.ttl = ttl_seconds

    async def get(self, order_id: int) -> datetime | None:
        try:
            raw = await self.redis.get(f"dispatch:eta:{order_id}")
            return datetime.fromisoformat(raw) if raw else None
        except Exception:
            log.warning("eta memory read failed", exc_info=True)
            return None

    async def set(self, order_id: int, eta: datetime) -> None:
        try:
            await self.redis.set(f"dispatch:eta:{order_id}", eta.isoformat(), ex=self.ttl)
        except Exception:
            log.warning("eta memory write failed", exc_info=True)


class Throttle:
    def __init__(
        self,
        fn: Callable[[int], Awaitable[None]],
        min_interval: float = 10.0,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.fn = fn
        self.min_interval = min_interval
        self._monotonic = monotonic
        self._last: dict[int, float] = {}
        self._scheduled: dict[int, asyncio.TimerHandle] = {}
        self._tasks: set[asyncio.Task] = set()

    def request(self, key: int) -> None:
        if key in self._scheduled:
            return  # уже запланировано: сольётся
        delay = max(0.0, self._last.get(key, float("-inf")) + self.min_interval - self._monotonic())
        loop = asyncio.get_running_loop()
        self._scheduled[key] = loop.call_later(delay, self._fire, key)

    def _fire(self, key: int) -> None:
        self._scheduled.pop(key, None)
        self._last[key] = self._monotonic()
        task = asyncio.get_running_loop().create_task(self._run(key))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run(self, key: int) -> None:
        try:
            await self.fn(key)
        except Exception:
            log.exception("recalculation failed for courier %s", key)

    async def stop(self) -> None:
        for handle in self._scheduled.values():
            handle.cancel()
        self._scheduled.clear()
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)


class RouteRecalculator:
    def __init__(
        self,
        core: CoreGateway,
        tracking: TrackingGateway,
        session_factory: Callable[[], Any],
        publisher: Any,
        eta_memory: EtaMemory,
        *,
        min_interval_seconds: float = 10.0,
        save_route: Callable[..., Awaitable[Any]] | None = None,
        clear_route: Callable[..., Awaitable[Any]] | None = None,
        request_cls: type | None = None,
        point_cls: type | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        if save_route is None or clear_route is None:
            from app.modules.routing import service as routing_service

            save_route = save_route or routing_service.save_route
            clear_route = clear_route or routing_service.clear_route
        if request_cls is None:
            from app.modules.routing.schemas import RouteBuildRequest as request_cls
        if point_cls is None:
            from app.modules.routing.schemas import RoutePoint as point_cls
        self.core, self.tracking = core, tracking
        self.session_factory = session_factory
        self.publisher = publisher
        self.eta_memory = eta_memory
        self._save_route = save_route
        self._clear_route = clear_route
        self._request_cls = request_cls
        self._point_cls = point_cls
        self._clock = clock
        self._throttle = Throttle(self.recalculate, min_interval_seconds)

    def request(self, courier_id: int) -> None:
        self._throttle.request(courier_id)

    async def stop(self) -> None:
        await self._throttle.stop()

    async def recalculate(self, courier_id: int) -> None:
        try:
            orders = await self.core.active_orders(courier_id)
        except GatewayUnavailable as exc:
            log.warning("route recalculation skipped for courier %s: %s", courier_id, exc)
            return

        if not orders:
            # Последний заказ доставлен/отменён: маршрут больше не актуален.
            async with self.session_factory() as session:
                await self._clear_route(courier_id, session)
            return

        try:
            position = await self.tracking.position(courier_id)
        except GatewayUnavailable as exc:
            log.warning("route recalculation skipped for courier %s: %s", courier_id, exc)
            return

        degraded = position is None
        points = plan_stops(orders, self._point_cls, degraded=degraded)
        if not points:
            async with self.session_factory() as session:
                await self._clear_route(courier_id, session)
            return

        if position is not None:
            start_lat, start_lon = position.lat, position.lon
        else:
            # Позиции нет: считаем от первой остановки и помечаем маршрут degraded.
            start_lat, start_lon = points[0].lat, points[0].lon

        request = self._request_cls(
            courier_id=courier_id,
            courier_lat=start_lat,
            courier_lon=start_lon,
            points=points,
        )
        async with self.session_factory() as session:
            route = await self._save_route(request, session)

        arrivals = estimate_arrivals(
            start_lat,
            start_lon,
            route.stops,
            self._clock(),
            leg_durations_seconds=route.leg_durations_seconds,
        )
        await self._publish_eta_changes(orders, arrivals)

    async def _publish_eta_changes(
        self,
        orders: Sequence[OrderSnapshot],
        arrivals: dict[int, datetime],
    ) -> None:
        for order in orders:
            new_eta = arrivals.get(order.order_id)
            if new_eta is None:
                continue

            # Сравниваем с последним отправленным ETA, а если его ещё нет —
            # с ожидаемым временем из заказа. Если нет ни того, ни другого,
            # это первый расчёт: публикуем его с previous_eta=null, иначе
            # клиент вообще не узнает ETA до первого значимого сдвига.
            previous = await self.eta_memory.get(order.order_id)
            if previous is None:
                previous = order.expected_at
            if previous is not None and not should_publish_eta(previous, new_eta):
                continue

            event = OrderEtaChanged(
                order_id=order.order_id,
                client_id=order.client_id,
                previous_eta=previous,
                new_eta=new_eta,
            )
            await self.publisher.publish(EventEnvelope.wrap(event, producer="dispatch"))
            await self.eta_memory.set(order.order_id, new_eta)
            log.info(
                "order.eta_changed order=%s previous=%s new=%s",
                order.order_id,
                previous,
                new_eta,
            )
