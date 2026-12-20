"""Ключи партнёра: регистрация, хэширование, перевыпуск (задачи 14–15).

Ключ показывается ровно один раз: в БД — sha256-хэш (миграция 0003),
повторно значение не запрашивается. Перевыпуск атомарен: старый ключ
умирает (401), новый живой. Секрет вебхука выдаётся вместе с ключом.
"""
from __future__ import annotations

import re

from tests.partners.conftest import partner_headers, register_partner, partner_row

_PK_TEST_RE = re.compile(r"^pk_test_[0-9a-f]{32}$")
_PK_LIVE_RE = re.compile(r"^pk_live_[0-9a-f]{32}$")


class TestRegister:
    def test_register_issues_test_key_once(self, client):
        body = register_partner(client, name="Магазин «Ромашка»")

        assert body["status"] == "pending"
        assert _PK_TEST_RE.match(body["api_key"]), body["api_key"]
        # Секрет вебхука выдаётся вместе с ключом (задача 15).
        assert re.match(r"^[0-9a-f]{64}$", body["webhook_secret"])
        # В БД лежит ХЭШ ключа, не сам ключ.
        row = partner_row(body["partner_id"])
        assert row.api_key != body["api_key"]
        assert len(row.api_key) == 64 and row.webhook_secret == body["webhook_secret"]

    def test_register_with_webhook_url(self, client):
        body = register_partner(
            client, name="Кофейня «Зерно»",
            webhook_url="https://shop.example.com/webhooks/delivery",
        )
        row = partner_row(body["partner_id"])
        assert row.webhook_url == "https://shop.example.com/webhooks/delivery"

    def test_register_webhook_http_rejected(self, client):
        r = client.post(
            "/v1/partners/register",
            json={"name": "Магазин X", "webhook_url": "http://shop.example.com/wh"},
        )
        assert r.status_code == 422  # только https (задача 15)

    def test_register_duplicate_name_409(self, client):
        register_partner(client, name="Торговый дом «Пятёрочка»")
        r = client.post(
            "/v1/partners/register", json={"name": "Торговый дом «Пятёрочка»"}
        )
        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "name_exists"


class TestApiKeyAuth:
    """401/403 без токена и с чужим ключом; 403 для blocked/rejected."""

    def test_missing_key_401(self, client):
        assert client.post("/v1/partners/orders", json={}).status_code == 401

    def test_garbage_key_401(self, client):
        r = client.post(
            "/v1/partners/orders", json={}, headers=partner_headers("not-a-key")
        )
        assert r.status_code == 401

    def test_unknown_key_401(self, client):
        r = client.post(
            "/v1/partners/orders",
            json={},
            headers=partner_headers("pk_test_" + "0" * 32),
        )
        assert r.status_code == 401

    def test_blocked_partner_403(self, client):
        body = register_partner(client, name="Магазин «Блок»")
        from tests.partners.conftest import set_partner_status

        set_partner_status(body["partner_id"], "blocked")
        r = client.post(
            "/v1/partners/orders", json={}, headers=partner_headers(body["api_key"])
        )
        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "partner_blocked"

    def test_rejected_partner_403(self, client):
        body = register_partner(client, name="Магазин «Отказ»")
        from tests.partners.conftest import set_partner_status

        set_partner_status(body["partner_id"], "rejected")
        r = client.post(
            "/v1/partners/orders", json={}, headers=partner_headers(body["api_key"])
        )
        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "partner_rejected"


class TestReissue:
    def test_reissue_kills_old_key(self, client):
        first = register_partner(client, name="Магазин «Перевыпуск»")
        old_key = first["api_key"]

        r = client.post("/v1/partners/key/reissue", headers=partner_headers(old_key))
        assert r.status_code == 200, r.text
        second = r.json()

        # Новый ключ — тоже тестовый (партнёр в pending), но другой.
        assert _PK_TEST_RE.match(second["api_key"])
        assert second["api_key"] != old_key
        assert re.match(r"^[0-9a-f]{64}$", second["webhook_secret"])
        assert second["webhook_secret"] != first["webhook_secret"]

        # Старый ключ мёртв (401), новый работает.
        assert (
            client.post("/v1/partners/orders", json={}, headers=partner_headers(old_key)).status_code
            == 401
        )
        from tests.partners.conftest import create_partner_order

        ok = create_partner_order(client, second["api_key"], "R-1")
        assert ok.status_code == 201, ok.text

    def test_reissue_after_approve_gives_live_key(self, client):
        body = register_partner(client, name="Магазин «Одобрен»")
        from tests.partners.conftest import set_partner_status

        set_partner_status(body["partner_id"], "active")
        r = client.post(
            "/v1/partners/key/reissue", headers=partner_headers(body["api_key"])
        )
        assert r.status_code == 200
        # Approve партнёра = ключ «Тестовый → Рабочий» (M5/задача 12).
        assert _PK_LIVE_RE.match(r.json()["api_key"]), r.json()["api_key"]
