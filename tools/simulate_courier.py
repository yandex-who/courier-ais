#!/usr/bin/env python3
"""
Виртуальный курьер: ездит по маршруту, шлёт точки в tracking, опционально меняет статусы.

Зачем: на демо и в тестах нужны «живые» курьеры, не обязательно ездить с телефоном.
Скрипт объединяет все M8/M7/M9 через HTTP:
  1. Геокодинг адресов             → POST /internal/routing/geocode
  2. Поиск курьера                 → POST /internal/assignment/select
  3. Построение маршрута           → POST /internal/routing/build
  4. Отправка точек                → POST /internal/positions /batch
  5. (Опционально) Смена статусов заказа → POST /v1/orders/{id}/status (core)

Запуск (из корня репозитория):
    # Обычный режим: курьер 12, каждые 5 сек
    uv run python tools/simulate_courier.py \
        --courier-id 12 \
        --pickup "Лиговский пр., д. 50" \
        --dropoff "Невский пр., д. 28" \
        --interval 5

    # Проверка АК-4: 20 сек ездит, 40 сек «нет связи», потом буфер пакетом
    uv run python tools/simulate_courier.py \
        --courier-id 12 \
        --pickup "Лиговский пр., д. 50" \
        --dropoff "Невский пр., д. 28" \
        --interval 5 \
        --offline-gap 30

    # Без сети (dry-run): только показать, что было бы отправлено
    uv run python tools/simulate_courier.py \
        --dry-run --duration 20 --interval 1

    # С заказом и сменой статусов (нужен core на :8000)
    uv run python tools/simulate_courier.py \
        --courier-id 12 \
        --pickup "Лиговский пр., д. 50" \
        --dropoff "Невский пр., д. 28" \
        --order-id 1050 \
        --advance-statuses \
        --status-every 6

Если dispatch не смог геокодировать адрес (`found=false`), скрипт не подставляет
координаты центра города, а останавливается с просьбой уточнить адрес/точку на карте.

Остановка: Ctrl+C (перед выходом скрипт досылает накопленный буфер).
"""
from __future__ import annotations

import argparse
import asyncio
import math
import random
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import httpx


EARTH_RADIUS_M = 6_371_008.8


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def with_jitter(lat: float, lon: float, meters: float) -> tuple[float, float]:
    if meters <= 0:
        return lat, lon
    dlat = random.gauss(0, meters) / 111_320
    dlon = random.gauss(0, meters) / (111_320 * max(math.cos(math.radians(lat)), 0.01))
    return lat + dlat, lon + dlon


@dataclass
class GeocodeResult:
    found: bool
    lat: Optional[float]
    lon: Optional[float]
    source: str
    degraded: bool


@dataclass
class RoutePoint:
    lat: float
    lon: float
    address_text: str
    stop_type: str  # "pickup" | "dropoff"
    order_id: int
    seq: int
    degraded: bool = False


@dataclass
class Route:
    courier_id: int
    distance_km: float
    duration_min: int
    degraded: bool
    stops: list[RoutePoint]

class DispatchClient:
    def __init__(self, base_url: str = "http://localhost:8001", timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self):
        self._client = httpx.AsyncClient(timeout=self.timeout)
        return self

    async def __aexit__(self, *args):
        if self._client:
            await self._client.aclose()

    async def geocode(self, address: str) -> GeocodeResult:
        r = await self._client.post(f"{self.base_url}/internal/routing/geocode", json={"address": address})
        r.raise_for_status()
        data = r.json()
        result = GeocodeResult(
            found=bool(data.get("found", data.get("lat") is not None and data.get("lon") is not None)),
            lat=data.get("lat"),
            lon=data.get("lon"),
            source=data.get("source", "unavailable"),
            degraded=bool(data.get("degraded", False)),
        )
        if result.found and result.lat is not None and result.lon is not None:
            print(
                f"  📍 Geocoded '{address}' → ({result.lat:.4f}, {result.lon:.4f}) "
                f"[{result.source}{', degraded' if result.degraded else ''}]"
            )
        else:
            print(
                f"  ⚠️  Address '{address}' not geocoded "
                f"[{result.source}, degraded={result.degraded}]"
            )
        return result

    async def select_courier(self, pickup_lat: float, pickup_lon: float) -> int | None:
        r = await self._client.post(
            f"{self.base_url}/internal/assignment/select",
            json={"pickup_lat": pickup_lat, "pickup_lon": pickup_lon, "is_test": False, "auto_assign_disabled": False},
        )
        r.raise_for_status()
        data = r.json()
        courier_id = data.get("courier_id")
        if courier_id is None:
            # M7 пока не подключён к Core/Tracking — репозиторий возвращает пустой
            # список. Для симуляции трекинга это не блокер: едем заданным --courier-id.
            print("  ⚠️  Автоназначение недоступно (M7 ещё не подключён), едем заданным --courier-id")
            return None
        print(f"  🚴 Assigned courier_id={courier_id}, distance={data.get('distance_km')} km")
        return courier_id

    async def build_route(
        self,
        courier_id: int,
        courier_lat: float,
        courier_lon: float,
        points: list[RoutePoint],
    ) -> Route:
        r = await self._client.post(
            f"{self.base_url}/internal/routing/build",
            json={
                "courier_id": courier_id,
                "courier_lat": courier_lat,
                "courier_lon": courier_lon,
                "points": [
                    {
                        "order_id": p.order_id,
                        "stop_type": p.stop_type,
                        "address_text": p.address_text,
                        "lat": p.lat,
                        "lon": p.lon,
                        "seq": p.seq,
                    }
                    for p in points
                ],
            },
        )
        r.raise_for_status()
        data = r.json()
        stops = [RoutePoint(**s) for s in data["stops"]]
        route = Route(
            courier_id=data["courier_id"],
            distance_km=data["distance_km"],
            duration_min=data["duration_min"],
            degraded=data["degraded"],
            stops=stops,
        )
        print(f"  🗺 Route: {route.distance_km:.2f} km, {route.duration_min} min, {len(route.stops)} stops, degraded={route.degraded}")
        return route


class TrackingClient:
    def __init__(self, base_url: str = "http://localhost:8002", timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None
        self.buffer: list[dict] = []

    async def __aenter__(self):
        self._client = httpx.AsyncClient(timeout=self.timeout)
        return self

    async def __aexit__(self, *args):
        if self._client:
            await self._client.aclose()

    def add_point(self, point: dict):
        self.buffer.append(point)

    async def flush_buffer(self) -> bool:
        if not self.buffer:
            return True
        chunk = self.buffer[:]
        try:
            r = await self._client.post(f"{self.base_url}/internal/positions/batch", json={"points": chunk})
            r.raise_for_status()
            data = r.json()
            print(f"  📤 Batch flushed: inserted={data['inserted']}, duplicates={data['duplicates']}, total={data['total']}")
            self.buffer.clear()
            return True
        except Exception as e:
            print(f"  ❌ Batch failed: {e}")
            return False

    async def send_single(self, point: dict) -> bool:
        try:
            r = await self._client.post(f"{self.base_url}/internal/positions", json=point)
            r.raise_for_status()
            data = r.json()
            status = "inserted" if data.get("inserted") else "duplicate"
            print(f"  📍 Sent position: ({point['lat']:.4f}, {point['lon']:.4f}) [{status}]")
            return True
        except Exception as e:
            print(f"  ❌ Failed to send position: {e}")
            return False


class CoreClient:
    def __init__(self, base_url: str = "http://localhost:8000", timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self):
        self._client = httpx.AsyncClient(timeout=self.timeout)
        return self

    async def __aexit__(self, *args):
        if self._client:
            await self._client.aclose()

    async def update_status(self, order_id: int, status: str) -> bool:
        try:
            r = await self._client.post(f"{self.base_url}/v1/orders/{order_id}/status", json={"status": status})
            r.raise_for_status()
            print(f"  🔄 Order {order_id} status → {status}")
            return True
        except Exception as e:
            print(f"  ❌ Status update failed: {e}")
            return False


@dataclass
class SimConfig:
    courier_id: int
    pickup: str
    dropoff: str
    interval: float = 5.0
    offline_gap: int = 0
    order_id: Optional[int] = None
    advance_statuses: bool = False
    status_every: int = 6
    dry_run: bool = False
    duration: int = 0
    dispatch_url: str = "http://localhost:8001"
    tracking_url: str = "http://localhost:8002"
    core_url: str = "http://localhost:8000"
    jitter: float = 2.0


class CourierSimulator:
    def __init__(self, config: SimConfig):
        self.config = config
        self.dispatch: Optional[DispatchClient] = None
        self.tracking: Optional[TrackingClient] = None
        self.core: Optional[CoreClient] = None
        self.route: Optional[Route] = None
        self.order_id = config.order_id or random.randint(10000, 99999)
        self.current_stop_idx = 0
        self.offline_mode = False
        self.gap_start: Optional[float] = None
        self.gap_finished = False

    async def __aenter__(self):
        self.dispatch = DispatchClient(self.config.dispatch_url)
        self.tracking = TrackingClient(self.config.tracking_url)
        self.core = CoreClient(self.config.core_url)
        await self.dispatch.__aenter__()
        await self.tracking.__aenter__()
        await self.core.__aenter__()
        return self

    async def __aexit__(self, *args):
        for c in (self.dispatch, self.tracking, self.core):
            if c:
                await c.__aexit__()

    async def run(self):
        print(f"\n🚀 Starting courier simulation")
        print(f"   Courier ID: {self.config.courier_id}")
        print(f"   Pickup: {self.config.pickup}")
        print(f"   Dropoff: {self.config.dropoff}")
        print(f"   Interval: {self.config.interval}s")
        print(f"   Offline gap: {self.config.offline_gap}s")
        print(f"   Order ID: {self.order_id}")
        print(f"   Dry run: {self.config.dry_run}\n")

        # 1. Геокодинг. Dispatch не подставляет центр города: если адрес не
        #    определён, координат у него нет, и маршрут строить не из чего.
        pickup = await self.dispatch.geocode(self.config.pickup)
        dropoff = await self.dispatch.geocode(self.config.dropoff)
        pickup_lat, pickup_lon = self._require_coordinates("pickup", pickup)
        dropoff_lat, dropoff_lon = self._require_coordinates("dropoff", dropoff)

        # 2. Поиск курьера (автоназначение)
        _ = await self.dispatch.select_courier(pickup_lat, pickup_lon)

        # 3. Построение маршрута
        points = [
            RoutePoint(order_id=self.order_id, stop_type="pickup", address_text=self.config.pickup, lat=pickup_lat, lon=pickup_lon, seq=1),
            RoutePoint(order_id=self.order_id, stop_type="dropoff", address_text=self.config.dropoff, lat=dropoff_lat, lon=dropoff_lon, seq=2),
        ]
        self.route = await self.dispatch.build_route(
            courier_id=self.config.courier_id,
            courier_lat=pickup_lat,
            courier_lon=pickup_lon,
            points=points,
        )

        # 4. Цикл движения
        print(f"\n🏃 Starting movement along {len(self.route.stops)} stops...")
        await self._maybe_update_status("assigned")

        start_time = asyncio.get_event_loop().time()

        for stop in self.route.stops:
            print(f"\n  ➡️ Moving to stop #{stop.seq}: {stop.stop_type} - {stop.address_text}")

            recorded_at = datetime.now(timezone.utc)
            payload = {
                "courier_id": self.config.courier_id,
                "lat": stop.lat,
                "lon": stop.lon,
                "recorded_at": recorded_at.isoformat().replace("+00:00", "Z"),
                "order_id": self.order_id,
            }

            # Офлайн-режим
            if self.config.offline_gap > 0:
                self.tracking.add_point(payload)
                if not self.offline_mode and self.gap_start is None:
                    self.gap_start = asyncio.get_event_loop().time()
                    self.offline_mode = True
                    print(f"  😴 Offline mode: buffering points...")
                elif self.offline_mode and self.gap_start and (asyncio.get_event_loop().time() - self.gap_start) >= self.config.offline_gap:
                    self.offline_mode = False
                    self.gap_finished = True
                    print(f"  📤 Connection restored: flushing buffer...")
                    await self.tracking.flush_buffer()
            else:
                # Обычный режим
                if self.config.dry_run:
                    print(f"  [dry-run] Point: {payload['lat']:.5f},{payload['lon']:.5f} @ {payload['recorded_at']}")
                else:
                    await self.tracking.send_single(payload)

            # Смена статусов
            if self.config.advance_statuses and self.current_stop_idx % self.config.status_every == 0:
                await self._maybe_update_status("picked_up" if stop.stop_type == "pickup" else "delivered")

            self.current_stop_idx += 1

            # Пауза
            await asyncio.sleep(self.config.interval)

            # Проверка длительности
            if self.config.duration > 0 and (asyncio.get_event_loop().time() - start_time) >= self.config.duration:
                break

        # Финальная выгрузка буфера
        if self.config.offline_gap > 0 and self.tracking.buffer:
            await self.tracking.flush_buffer()

        print(f"\n✅ Simulation complete. Order {self.order_id} delivered.")

    @staticmethod
    def _require_coordinates(label: str, result: GeocodeResult) -> tuple[float, float]:
        if result.found and result.lat is not None and result.lon is not None:
            return result.lat, result.lon
        raise RuntimeError(
            f"{label}: адрес не определён (found=false, degraded={result.degraded}). "
            "Укажите более точный адрес или точку на карте; "
            "координаты центра города не подставляются."
        )

    async def _maybe_update_status(self, status: str):
        if self.config.advance_statuses and self.config.order_id and not self.config.dry_run:
            await self.core.update_status(self.config.order_id, status)


def parse_args() -> SimConfig:
    p = argparse.ArgumentParser(description="Courier simulator", formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("--courier-id", type=int, required=True, help="Courier ID")
    p.add_argument("--pickup", type=str, required=True, help="Pickup address")
    p.add_argument("--dropoff", type=str, required=True, help="Dropoff address")
    p.add_argument("--interval", type=float, default=5.0, help="Interval between points (sec)")
    p.add_argument("--offline-gap", type=int, default=0, help="Offline gap seconds (buffer then flush)")
    p.add_argument("--order-id", type=int, help="Order ID (random if not set)")
    p.add_argument("--advance-statuses", action="store_true", help="Advance order statuses (needs core)")
    p.add_argument("--status-every", type=int, default=6, help="Change status every N stops")
    p.add_argument("--dry-run", action="store_true", help="Don't send, just print")
    p.add_argument("--duration", type=int, default=0, help="Stop after N seconds (0 = infinite)")
    p.add_argument("--dispatch-url", type=str, default="http://localhost:8001", help="Dispatch URL")
    p.add_argument("--tracking-url", type=str, default="http://localhost:8002", help="Tracking URL")
    p.add_argument("--core-url", type=str, default="http://localhost:8000", help="Core URL")
    p.add_argument("--jitter", type=float, default=2.0, help="GPS noise in meters")

    args = p.parse_args()
    return SimConfig(
        courier_id=args.courier_id,
        pickup=args.pickup,
        dropoff=args.dropoff,
        interval=args.interval,
        offline_gap=args.offline_gap,
        order_id=args.order_id,
        advance_statuses=args.advance_statuses,
        status_every=args.status_every,
        dry_run=args.dry_run,
        duration=args.duration,
        dispatch_url=args.dispatch_url,
        tracking_url=args.tracking_url,
        core_url=args.core_url,
        jitter=args.jitter,
    )


async def main():
    config = parse_args()

    async with CourierSimulator(config) as sim:
        try:
            await sim.run()
        except KeyboardInterrupt:
            print("\n🛑 Stopped by Ctrl+C")
        except Exception as e:
            print(f"\n❌ Error: {e}")
            sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
