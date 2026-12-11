from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)

SEND_TIMEOUT_SECONDS = 2.0


def to_client_message(raw: str | bytes | None) -> str | None:
    if not raw:
        return None
    try:
        d = json.loads(raw)
        return json.dumps(
            {"type": "position", "lat": float(d["lat"]), "lon": float(d["lon"]), "recorded_at": str(d["recorded_at"])}
        )
    except (ValueError, KeyError, TypeError):
        return None


@dataclass(eq=False)
class Client:
    websocket: Any
    user_id: int
    order_id: int
    courier_id: int

    async def send(self, text: str) -> None:
        await self.websocket.send_text(text)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        await self.websocket.close(code=code, reason=reason)


@dataclass
class Hub:
    _by_courier: dict[int, set[Client]] = field(default_factory=lambda: defaultdict(set))
    _by_order: dict[int, set[Client]] = field(default_factory=lambda: defaultdict(set))

    def add(self, client: Client) -> None:
        self._by_courier[client.courier_id].add(client)
        self._by_order[client.order_id].add(client)

    def remove(self, client: Client) -> None:
        for index, key in ((self._by_courier, client.courier_id), (self._by_order, client.order_id)):
            bucket = index.get(key)
            if bucket is not None:
                bucket.discard(client)
                if not bucket:
                    index.pop(key, None)

    @property
    def count(self) -> int:
        return len({c for bucket in self._by_courier.values() for c in bucket})

    async def publish_position(self, courier_id: int, raw: str | bytes) -> int:
        message = to_client_message(raw)
        clients = list(self._by_courier.get(courier_id, ()))
        if message is None or not clients:
            return 0

        async def one(client: Client) -> bool:
            try:
                await asyncio.wait_for(client.send(message), SEND_TIMEOUT_SECONDS)
                return True
            except Exception:
                log.info("dropping broken websocket client of order %s", client.order_id)
                self.remove(client)  # медленный или оборванный клиент не задерживает остальных
                return False

        results = await asyncio.gather(*(one(c) for c in clients))
        return sum(results)

    async def close_order(self, order_id: int, code: int = 1000, reason: str = "order finished") -> int:
        clients = list(self._by_order.get(order_id, ()))
        for client in clients:
            try:
                await client.close(code, reason)
            except Exception:
                pass
            self.remove(client)
        return len(clients)
