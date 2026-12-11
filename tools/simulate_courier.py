#!/usr/bin/env python3
"""
Виртуальный курьер: ездит по маршруту, шлёт точки в tracking, показывает карту.

Зачем: сверить маршрут, который построил dispatch через OSRM. Скрипт принимает
координаты (геокодер не нужен), строит маршрут и открывает HTML-карту.

Запуск (из корня репозитория):
    uv run python tools/simulate_courier.py \\
        --courier-id 12 \\
        --pickup-lat 59.9343 --pickup-lon 30.3351 \\
        --dropoff-lat 59.9275 --dropoff-lon 30.3600 \\
        --duration 10

После построения маршрута открывается HTML-карта с дорожной линией (OSRM).
Отключить: --no-map; не открывать браузер: --no-open.

Остановка: Ctrl+C.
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

from route_map import render_route_map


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
    geometry: Optional[dict] = None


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

    async def select_courier(self, pickup_lat: float, pickup_lon: float) -> int | None:
        r = await self._client.post(
            f"{self.base_url}/internal/assignment/select",
            json={"pickup_lat": pickup_lat, "pickup_lon": pickup_lon, "is_test": False, "auto_assign_disabled": False},
        )
        r.raise_for_status()
        data = r.json()
        courier_id = data.get("courier_id")
        if courier_id is not None:
            print(f"  🚴 Назначен courier_id={courier_id}, distance={data.get('distance_km')} km")
        return courier_id

    @staticmethod
    def _route_from_payload(data: dict) -> Route:
        return Route(
            courier_id=data["courier_id"],
            distance_km=data["distance_km"],
            duration_min=data["duration_min"],
            degraded=data["degraded"],
            stops=[RoutePoint(**s) for s in data["stops"]],
            geometry=data.get("geometry"),
        )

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
        route = self._route_from_payload(r.json())
        points_count = len(route.geometry.get("coordinates", [])) if route.geometry else 0
        print(
            f"  🗺 Маршрут: {route.distance_km:.2f} км, {route.duration_min} мин, "
            f"{len(route.stops)} остановок, {points_count} точек геометрии, "
            f"degraded={route.degraded}"
        )
        return route

    async def get_route(self, courier_id: int) -> Route | None:
        """Читает сохранённый маршрут — тот же ответ, что получит мобильное приложение."""
        r = await self._client.get(f"{self.base_url}/internal/routing/{courier_id}")
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return self._route_from_payload(r.json())


class TrackingClient:
    def __init__(self, base_url: str = "http://localhost:8002", timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self):
        self._client = httpx.AsyncClient(timeout=self.timeout)
        return self

    async def __aexit__(self, *args):
        if self._client:
            await self._client.aclose()

    async def send_single(self, point: dict) -> bool:
        try:
            r = await self._client.post(f"{self.base_url}/internal/positions", json=point)
            r.raise_for_status()
            data = r.json()
            status = "inserted" if data.get("inserted") else "duplicate"
            print(f"  📍 Позиция: ({point['lat']:.5f}, {point['lon']:.5f}) — {status}")
            return True
        except Exception as e:
            print(f"  ❌ Ошибка отправки: {e}")
            return False


@dataclass
class SimConfig:
    courier_id: int
    pickup_lat: float
    pickup_lon: float
    dropoff_lat: float
    dropoff_lon: float
    interval: float = 5.0
    order_id: Optional[int] = None
    dry_run: bool = False
    duration: int = 0
    show_map: bool = True
    map_out: Optional[str] = None
    open_browser: bool = True
    dispatch_url: str = "http://localhost:8001"
    tracking_url: str = "http://localhost:8002"
    jitter: float = 2.0


class CourierSimulator:
    def __init__(self, config: SimConfig):
        self.config = config
        self.dispatch: Optional[DispatchClient] = None
        self.tracking: Optional[TrackingClient] = None
        self.route: Optional[Route] = None
        self.courier_id = config.courier_id
        self.order_id = config.order_id or random.randint(10000, 99999)

    async def __aenter__(self):
        self.dispatch = DispatchClient(self.config.dispatch_url)
        self.tracking = TrackingClient(self.config.tracking_url)
        await self.dispatch.__aenter__()
        await self.tracking.__aenter__()
        return self

    async def __aexit__(self, *args):
        for c in (self.dispatch, self.tracking):
            if c:
                await c.__aexit__()

    async def run(self):
        cfg = self.config
        print(
            f"\n🚀 Симуляция курьера #{cfg.courier_id}\n"
            f"   Забор: ({cfg.pickup_lat:.4f}, {cfg.pickup_lon:.4f})\n"
            f"   Доставка: ({cfg.dropoff_lat:.4f}, {cfg.dropoff_lon:.4f})\n"
            f"   Интервал: {cfg.interval} с\n"
            f"   Заказ: #{self.order_id}\n"
            f"   Dry-run: {cfg.dry_run}\n"
            f"   Карта: {cfg.show_map}\n"
        )

        # Построение маршрута через dispatch
        points = [
            RoutePoint(
                order_id=self.order_id, stop_type="pickup",
                address_text=f"{cfg.pickup_lat:.5f},{cfg.pickup_lon:.5f}",
                lat=cfg.pickup_lat, lon=cfg.pickup_lon, seq=1,
            ),
            RoutePoint(
                order_id=self.order_id, stop_type="dropoff",
                address_text=f"{cfg.dropoff_lat:.5f},{cfg.dropoff_lon:.5f}",
                lat=cfg.dropoff_lat, lon=cfg.dropoff_lon, seq=2,
            ),
        ]
        self.route = await self.dispatch.build_route(
            courier_id=cfg.courier_id,
            courier_lat=cfg.pickup_lat,
            courier_lon=cfg.pickup_lon,
            points=points,
        )

        # Проверка сохранения: читаем маршрут тем же эндпоинтом, что и мобилка
        saved = await self.dispatch.get_route(cfg.courier_id)
        if saved is not None:
            self.route = saved
            print("  💾 Маршрут сохранён и прочитан из БД")

        # Карта
        if cfg.show_map:
            map_path = render_route_map(
                courier_id=cfg.courier_id,
                distance_km=self.route.distance_km,
                duration_min=self.route.duration_min,
                degraded=self.route.degraded,
                stops=self.route.stops,
                geometry=self.route.geometry,
                start=(cfg.pickup_lat, cfg.pickup_lon),
                assigned_courier_id=cfg.courier_id,
                output_path=cfg.map_out,
                open_browser=cfg.open_browser,
            )
            print(f"  🖼  Карта: {map_path}")

        # Движение по маршруту
        print(f"\n🏃 Движение по {len(self.route.stops)} остановкам...")
        start_time = asyncio.get_event_loop().time()

        for stop in self.route.stops:
            print(f"\n  ➡️ Остановка #{stop.seq}: {stop.stop_type}")

            lat, lon = with_jitter(stop.lat, stop.lon, cfg.jitter)
            payload = {
                "courier_id": cfg.courier_id,
                "lat": lat,
                "lon": lon,
                "recorded_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "order_id": self.order_id,
            }

            if cfg.dry_run:
                print(f"  [dry-run] {lat:.5f}, {lon:.5f}")
            else:
                await self.tracking.send_single(payload)

            await asyncio.sleep(cfg.interval)

            if cfg.duration > 0 and (asyncio.get_event_loop().time() - start_time) >= cfg.duration:
                break

        print(f"\n✅ Симуляция завершена. Заказ #{self.order_id}.")


def parse_args() -> SimConfig:
    p = argparse.ArgumentParser(
        description="Симулятор курьера: маршрут, карта, позиции в tracking",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("--courier-id", type=int, required=True, help="ID курьера")
    p.add_argument("--pickup-lat", type=float, required=True, help="Широта забора")
    p.add_argument("--pickup-lon", type=float, required=True, help="Долгота забора")
    p.add_argument("--dropoff-lat", type=float, required=True, help="Широта доставки")
    p.add_argument("--dropoff-lon", type=float, required=True, help="Долгота доставки")
    p.add_argument("--interval", type=float, default=5.0, help="Пауза между точками (сек)")
    p.add_argument("--order-id", type=int, help="ID заказа (случайный, если не указан)")
    p.add_argument("--dry-run", action="store_true", help="Не отправлять, только печатать")
    p.add_argument("--duration", type=int, default=0, help="Остановиться через N сек (0 = бесконечно)")
    p.add_argument("--map", dest="show_map", action=argparse.BooleanOptionalAction, default=True, help="Показать карту")
    p.add_argument("--map-out", type=str, help="Путь к HTML-файлу карты")
    p.add_argument("--open", dest="open_browser", action=argparse.BooleanOptionalAction, default=True, help="Открыть карту в браузере")
    p.add_argument("--dispatch-url", type=str, default="http://localhost:8001", help="URL dispatch")
    p.add_argument("--tracking-url", type=str, default="http://localhost:8002", help="URL tracking")
    p.add_argument("--jitter", type=float, default=2.0, help="Шум GPS в метрах")

    args = p.parse_args()
    return SimConfig(
        courier_id=args.courier_id,
        pickup_lat=args.pickup_lat,
        pickup_lon=args.pickup_lon,
        dropoff_lat=args.dropoff_lat,
        dropoff_lon=args.dropoff_lon,
        interval=args.interval,
        order_id=args.order_id,
        dry_run=args.dry_run,
        duration=args.duration,
        show_map=args.show_map,
        map_out=args.map_out,
        open_browser=args.open_browser,
        dispatch_url=args.dispatch_url,
        tracking_url=args.tracking_url,
        jitter=args.jitter,
    )


async def main():
    config = parse_args()

    async with CourierSimulator(config) as sim:
        try:
            await sim.run()
        except KeyboardInterrupt:
            print("\n🛑 Остановлено Ctrl+C")
        except Exception as e:
            print(f"\n❌ Ошибка: {e}")
            sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())