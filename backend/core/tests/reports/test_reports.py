"""Отчёты (M6, задача 16): агрегаты за период, среднее время только по
«Доставлен», НЭ8 (is_test не попадает в отчёты и CSV), CSV (BOM, «;»,
русские заголовки, Content-Disposition), роли и 422 на кривой период."""
from datetime import datetime, timedelta, timezone

import pytest

from tests.admin.conftest import (
    bearer,
    register,
    seed_history,
    seed_order,
    seed_partner,
    user_id_of,
)


@pytest.fixture()
def report_env(client):
    """Заказы в «сегодняшнем» периоде: по статусам, is_test, вне периода."""
    admin = register(client, "Админ", "admin@example.com", "+79117770002", "admin")
    client_user = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    courier = register(client, "Иван", "ivan@example.com", "+79117770003", "courier")
    client_uid = user_id_of(client_user["access_token"])

    o_created = seed_order(client_id=client_uid, status="created")
    o_cancelled = seed_order(client_id=client_uid, status="cancelled")

    # Два доставленных: 40 и 100 минут → среднее 70.0.
    o_del_40 = seed_order(client_id=client_uid, status="delivered")
    o_del_100 = seed_order(client_id=client_uid, status="delivered")

    # Момент «Доставлен» для журнала (created_at заказа задаём ниже).
    seed_history(o_del_40, "delivered", from_status="in_transit",
                 initiator="courier", created_at=datetime.now(timezone.utc))
    seed_history(o_del_100, "delivered", from_status="in_transit",
                 initiator="courier", created_at=datetime.now(timezone.utc))

    from app.db.session import AsyncSessionLocal
    from app.db import models
    import asyncio

    async def set_created():
        async with AsyncSessionLocal() as s:
            o40 = await s.get(models.Order, o_del_40)
            o100 = await s.get(models.Order, o_del_100)
            o40.created_at = datetime.now(timezone.utc) - timedelta(minutes=40)
            o100.created_at = datetime.now(timezone.utc) - timedelta(minutes=100)
            await s.commit()

    asyncio.run(set_created())

    # Тестовый доставленный (НЭ8) и заказ вне периода.
    o_test = seed_order(client_id=client_uid, status="delivered", is_test=True)
    o_old = seed_order(client_id=client_uid, status="delivered",
                       created_at=datetime.now(timezone.utc) - timedelta(days=30))

    # Партнёрский заказ (client_id IS NULL) — тоже в отчёте.
    partner_id = seed_partner(status="active")
    o_partner = seed_order(partner_id=partner_id, status="delivered",
                           external_id="SHOP-1")

    return {
        "admin": admin, "client": client_user, "courier": courier,
        "o_created": o_created, "o_cancelled": o_cancelled,
        "o_del_40": o_del_40, "o_del_100": o_del_100,
        "o_test": o_test, "o_old": o_old, "o_partner": o_partner,
        "client_uid": client_uid,
    }


def _today():
    return datetime.now(timezone.utc).date()


def _period(days_back: int = 7):
    today = _today()
    return str(today - timedelta(days=days_back)), str(today)


class TestOrdersReport:

    def test_aggregates(self, client, report_env):
        q = f"?date_from={_period()[0]}&date_to={_period()[1]}"
        r = client.get(f"/v1/reports/orders{q}",
                       headers=bearer(report_env["admin"]["access_token"]))
        assert r.status_code == 200, r.text
        body = r.json()
        # В периоде: created, cancelled, 2 delivered, партнёрский delivered.
        # НЭ8: is_test не считается; o_old создан 30 дней назад — вне периода.
        assert body["total_orders"] == 5
        assert body["delivered"] == 3
        assert body["cancelled"] == 1
        assert body["in_progress"] == 1
        assert body["by_status"]["created"] == 1
        assert body["date_from"] == _period()[0]
        assert body["date_to"] == _period()[1]

    def test_avg_only_over_delivered(self, client, report_env):
        """Среднее — только по «Доставлен»: (40+100)/2 = 70.0.

        Партнёрский delivered без записи журнала в среднее не попадает:
        время доставки неизвестно (это не догадка updated_at, а честное
        ограничение — заказы без журнала пропускаются).
        """
        q = f"?date_from={_period()[0]}&date_to={_period()[1]}"
        r = client.get(f"/v1/reports/orders{q}",
                       headers=bearer(report_env["admin"]["access_token"]))
        assert r.json()["avg_delivery_minutes"] == 70.0

    def test_empty_period_avg_null(self, client, report_env):
        """Нет доставленных с журналом — avg_delivery_minutes = null."""
        # Период в прошлом: только o_old (без журнала — delivered без записей).
        old = datetime.now(timezone.utc) - timedelta(days=30)
        q = f"?date_from={str(old.date())}&date_to={str(old.date())}"
        r = client.get(f"/v1/reports/orders{q}",
                       headers=bearer(report_env["admin"]["access_token"]))
        body = r.json()
        assert body["total_orders"] == 1
        assert body["avg_delivery_minutes"] is None

    def test_roles(self, client, report_env):
        q = f"?date_from={_period()[0]}&date_to={_period()[1]}"
        assert client.get(f"/v1/reports/orders{q}").status_code == 401
        r = client.get(f"/v1/reports/orders{q}",
                       headers=bearer(report_env["client"]["access_token"]))
        assert r.status_code == 403
        r2 = client.get(f"/v1/reports/orders{q}",
                        headers=bearer(report_env["courier"]["access_token"]))
        assert r2.status_code == 403

    def test_bad_period_422(self, client, report_env):
        h = bearer(report_env["admin"]["access_token"])
        # from > to.
        r = client.get(
            "/v1/reports/orders?date_from=2026-11-30&date_to=2026-11-01", headers=h)
        assert r.status_code == 422
        # Длиннее 366 дней.
        r2 = client.get(
            "/v1/reports/orders?date_from=2024-01-01&date_to=2026-12-31", headers=h)
        assert r2.status_code == 422
        # Кривая дата.
        r3 = client.get(
            "/v1/reports/orders?date_from=2026-13-01&date_to=2026-11-30", headers=h)
        assert r3.status_code == 422

    def test_date_to_inclusive(self, client, report_env):
        """date_to входит целиком: заказ «сегодня» виден при date_to=сегодня."""
        today = str(_today())
        r = client.get(
            f"/v1/reports/orders?date_from={today}&date_to={today}",
            headers=bearer(report_env["admin"]["access_token"]))
        assert r.status_code == 200
        assert r.json()["total_orders"] >= 1


class TestOrdersCsv:

    def test_csv_shape(self, client, report_env):
        q = f"?date_from={_period()[0]}&date_to={_period()[1]}"
        r = client.get(f"/v1/reports/orders/csv{q}",
                       headers=bearer(report_env["admin"]["access_token"]))
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].startswith("text/csv")
        assert "attachment; filename=" in r.headers["content-disposition"]

        text = r.text
        # UTF-8 BOM — Excel без него читает кириллицу кракозябрами.
        assert text.startswith("\ufeff")
        lines = text.split("\r\n")
        header = lines[0][len("\ufeff"):]
        assert header.split(";") == [
            "Номер заказа", "Создан", "Статус", "Доставлен",
            "Время доставки, мин", "Получатель", "Телефон получателя",
            "Откуда", "Куда", "Цена, руб.", "Клиент (id)", "Партнёр (id)",
            "Внешний номер",
        ]

        # Строки данных: 5 заказов периода (НЭ8: тестового в CSV нет).
        data_lines = [ln for ln in lines[1:] if ln]
        assert len(data_lines) == 5
        ids = {int(ln.split(";")[0]) for ln in data_lines}
        assert report_env["o_test"] not in ids
        assert {report_env["o_created"], report_env["o_cancelled"],
                report_env["o_del_40"], report_env["o_del_100"],
                report_env["o_partner"]} == ids

        # Доставленный: статус по-русски + минуты доставки.
        by_id = {int(ln.split(";")[0]): ln.split(";") for ln in data_lines}
        row40 = by_id[report_env["o_del_40"]]
        assert row40[2] == "Доставлен"
        assert row40[3] != ""  # Доставлен (дата)
        assert float(row40[4]) == 40.0
        # Созданный: времени доставки нет.
        row_created = by_id[report_env["o_created"]]
        assert row_created[2] == "Создан"
        assert row_created[3] == "" and row_created[4] == ""
        # Партнёрский: колонки клиента/партнёра/внешнего номера.
        row_partner = by_id[report_env["o_partner"]]
        assert row_partner[10] == ""           # Клиент (id)
        assert int(row_partner[11]) > 0        # Партнёр (id)
        assert row_partner[12] == "SHOP-1"     # Внешний номер

    def test_csv_roles_and_period(self, client, report_env):
        q = f"?date_from={_period()[0]}&date_to={_period()[1]}"
        assert client.get(f"/v1/reports/orders/csv{q}").status_code == 401
        r = client.get(f"/v1/reports/orders/csv{q}",
                       headers=bearer(report_env["client"]["access_token"]))
        assert r.status_code == 403
        r2 = client.get(
            "/v1/reports/orders/csv?date_from=2026-11-30&date_to=2026-11-01",
            headers=bearer(report_env["admin"]["access_token"]))
        assert r2.status_code == 422
