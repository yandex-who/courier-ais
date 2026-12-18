from __future__ import annotations
from dataclasses import dataclass
import httpx
from common import config


class ContactsUnavailable(Exception):
    """Core не ответил: отправку повторим позже."""


@dataclass(frozen=True)
class Contacts:
    email: str | None
    device_token: str | None


class CoreContactsClient:
    def __init__(self, client: httpx.AsyncClient, base_url: str | None = None) -> None:
        self.client = client
        self.base = (base_url or config.CORE_URL).rstrip("/")

    async def get(self, user_id: int) -> Contacts | None:
        try:
            response = await self.client.get(f"{self.base}/internal/users/{user_id}/contacts")
        except httpx.HTTPError as exc:
            raise ContactsUnavailable(type(exc).__name__) from exc
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise ContactsUnavailable(f"HTTP {response.status_code}")
        try:
            data = response.json()
            return Contacts(data.get("email") or None, data.get("device_token") or None)
        except (ValueError, AttributeError) as exc:
            raise ContactsUnavailable("ответ не по контракту") from exc
