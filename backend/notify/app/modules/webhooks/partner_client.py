from __future__ import annotations

from dataclasses import dataclass

import httpx

from common import config


class PartnerConfigUnavailable(Exception):
    """Core не ответил: обработку повторит consumer или следующая попытка отправки."""


@dataclass(frozen=True)
class WebhookConfig:
    url: str | None
    secret: str


class CorePartnerClient:
    def __init__(self, client: httpx.AsyncClient, base_url: str | None = None) -> None:
        self.client = client
        self.base = (base_url or config.CORE_URL).rstrip("/")

    async def get(self, partner_id: int) -> WebhookConfig | None:
        """None если партнёра нет. Контракт: GET /internal/partners/{id}/webhook -> {"url": str|null, "secret": str}."""
        try:
            response = await self.client.get(f"{self.base}/internal/partners/{partner_id}/webhook")
        except httpx.HTTPError as exc:
            raise PartnerConfigUnavailable(type(exc).__name__) from exc
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise PartnerConfigUnavailable(f"HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise PartnerConfigUnavailable("ответ не JSON") from exc
        if not isinstance(data, dict):
            raise PartnerConfigUnavailable("ответ не по контракту")
        url = data.get("url") or None
        secret = data.get("secret")
        if secret is not None and not isinstance(secret, str):
            raise PartnerConfigUnavailable("секрет вебхука не строка")
        if url is not None and not (isinstance(secret, str) and secret.strip()):
            raise PartnerConfigUnavailable("секрет вебхука не задан")
        return WebhookConfig(url if isinstance(url, str) else None, secret or "")
