"""Ревью PR partners: внутренняя ручка конфига вебхука (контракт notify).

GET /internal/partners/{id}/webhook → {"url": str|null, "secret": str};
404 — только «партнёра нет» (notify трактует 404 как «получателя нет»
и молча пропускает, поэтому «partner not found» обязан быть честным).
Скрыта из OpenAPI (include_in_schema=False), без JWT — docker-сеть.
"""
from __future__ import annotations

import asyncio

from tests.partners.conftest import register_partner

from app.db.session import AsyncSessionLocal
from app.db import models


def _set_webhook(partner_id, url, secret):
    """Прямо в БД: webhook_url / webhook_secret (имитация легаси-строки)."""

    async def run():
        async with AsyncSessionLocal() as s:
            partner = await s.get(models.Partner, partner_id)
            partner.webhook_url = url
            partner.webhook_secret = secret
            await s.commit()

    asyncio.run(run())


class TestInternalPartnerWebhook:
    def test_contract_url_and_secret(self, client):
        body = register_partner(
            client, name="Магазин «Контракт»", webhook_url="https://shop.example/hook"
        )
        r = client.get(f"/internal/partners/{body['partner_id']}/webhook")
        assert r.status_code == 200, r.text
        data = r.json()
        # Ровно контракт notify: url и secret, без лишних полей.
        assert set(data) == {"url", "secret"}
        assert data["url"] == "https://shop.example/hook"
        assert data["secret"] == body["webhook_secret"]

    def test_no_webhook_configured_url_none(self, client):
        """Партнёр есть, URL не задан → 200 с url=null (notify пропускает
        доставку, не ретраи и не DLQ)."""
        body = register_partner(client, name="Магазин «Без вебхука»")
        r = client.get(f"/internal/partners/{body['partner_id']}/webhook")
        assert r.status_code == 200
        assert r.json() == {
            "url": None,
            "secret": body["webhook_secret"],
        }

    def test_partner_not_found_404(self, client):
        """404 — только «партнёра нет» (это единственное 404 в контракте)."""
        r = client.get("/internal/partners/999999/webhook")
        assert r.status_code == 404, r.text
        assert r.json()["detail"]["code"] == "partner_not_found"

    def test_legacy_row_with_url_without_secret_backfilled(self, client):
        """Легаси-строка (url есть, secret NULL) закрыта миграцией 0004:
        после бэкфилла секрет непустой — «url без секрета» в API
        не встречается (иначе notify ушёл бы в ретраи/DLQ).

        Здесь проверяем поведение ручки на строке С секретом (как после
        0004); сам бэкфилл SQL-миграции проверяется отдельным прогоном
        миграции (SQLite-эмуляция ниже в модуле миграций не запускается).
        """
        body = register_partner(
            client, name="Магазин «Легаси+бэкфилл»", webhook_url="https://l.example/h"
        )
        # Имитируем легаси до бэкфилла: секрет пуст.
        _set_webhook(body["partner_id"], "https://l.example/h", None)
        # Бэкфилл миграции 0004 выдаёт секрет — эквивалент перевыпуска:
        from app.modules.partners.security import generate_webhook_secret

        _set_webhook(body["partner_id"], "https://l.example/h", generate_webhook_secret())
        r = client.get(f"/internal/partners/{body['partner_id']}/webhook")
        assert r.status_code == 200
        data = r.json()
        assert data["url"] == "https://l.example/h"
        assert data["secret"] and len(data["secret"]) == 64

    def test_hidden_from_openapi(self, client):
        """/internal/* нет в core.json: ручка межсервисная (Nginx — 404)."""
        from app.main import app

        schema = app.openapi()
        assert not any(p.startswith("/internal/") for p in schema["paths"])
        assert "/internal/partners/{partner_id}/webhook" not in schema["paths"]
