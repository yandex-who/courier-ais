from __future__ import annotations
from dataclasses import dataclass
import httpx
from common import config


class ParticipantCheckUnavailable(Exception):
    """Core не ответил: соединение закрываем с кодом 1011, пусть клиент переподключится позже."""


@dataclass(frozen=True)
class ParticipantInfo:
    is_participant: bool
    courier_id: int | None
    status: str | None


class CoreParticipantClient:
    def __init__(self, client: httpx.AsyncClient, base_url: str | None = None):
        self.client = client
        self.base = (base_url or config.CORE_URL).rstrip("/")

    async def check(self, order_id: int, user_id: int, role: str) -> ParticipantInfo | None:
        try:
            response = await self.client.get(
                f"{self.base}/internal/orders/{order_id}/participant", params={"user_id": user_id, "role": str(role)}
            )
        except httpx.HTTPError as exc:
            raise ParticipantCheckUnavailable(type(exc).__name__) from exc
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise ParticipantCheckUnavailable(f"HTTP {response.status_code}")

        try:
            data = response.json()
            courier_id = data.get("courier_id")
            return ParticipantInfo(
                bool(data["is_participant"]),
                int(courier_id) if courier_id is not None else None,
                data.get("status")
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ParticipantCheckUnavailable("ответ не по контракту") from exc
