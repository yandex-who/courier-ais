"""Смены курьера (ревью, пункт 2): shift/start|end меняют shift_status
в БД и публикуют courier.shift_changed одной транзакцией.

До этого эндпойнты были заглушками: статус в БД не менялся, автоназначение
не имело кандидатов (shift_status по умолчанию off). Здесь проверяем:
- изменение статуса в БД (а не только в ответе);
- событие courier.shift_changed в outbox с контрактными полями;
- идемпотентность: повторный вызов без смены статуса — 200 без события;
- 403 для роли не courier и для курьера без профиля.
"""
from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from common.enums import ShiftStatus
from common.event_models import CourierShiftChanged, EventEnvelope

from tests.orders.conftest import bearer, db_snapshot, register, seed_courier_profile, user_id_of


def _courier_row(courier_id: int):
    """Профиль курьера прямо из БД — статус в ответе и в БД обязан совпадать."""
    from app.db.session import AsyncSessionLocal
    from app.db import models

    async def run():
        async with AsyncSessionLocal() as s:
            return await s.get(models.Courier, courier_id)

    return asyncio.run(run())


def _shift_events():
    _, _, outbox = db_snapshot()
    return [row for row in outbox if row.event_type == "courier.shift_changed"]


@pytest.fixture()
def seeded(client: TestClient):
    """Курьер вне смены (off) — «утренний» сценарий выхода на смену."""
    courier = register(client, "Иван", "ivan@example.com", "+79111234567", "courier")
    uid = user_id_of(courier["access_token"])
    profile_id = seed_courier_profile(uid, shift="off")
    return {"courier": courier, "uid": uid, "profile_id": profile_id}


class TestStartShift:
    def test_sets_free_in_db_and_publishes_event(self, client, seeded):
        r = client.post("/v1/couriers/shift/start",
                        headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["courier_id"] == seeded["profile_id"]
        assert body["shift_status"] == ShiftStatus.FREE
        assert body["started_at"] is not None

        # Статус реально изменился в БД (заглушка его не меняла).
        row = _courier_row(seeded["profile_id"])
        assert row.shift_status == ShiftStatus.FREE

        # Событие в outbox с полями контракта CourierShiftChanged.
        events = _shift_events()
        assert len(events) == 1
        payload = EventEnvelope.model_validate(events[0].payload).parse()
        assert isinstance(payload, CourierShiftChanged)
        assert payload.courier_id == seeded["profile_id"]
        assert payload.shift_status == ShiftStatus.FREE

    def test_idempotent_no_spam(self, client, seeded):
        """Повторный start в статусе free — 200 без второго события."""
        first = client.post("/v1/couriers/shift/start",
                            headers=bearer(seeded["courier"]["access_token"]))
        assert first.status_code == 200

        second = client.post("/v1/couriers/shift/start",
                            headers=bearer(seeded["courier"]["access_token"]))
        assert second.status_code == 200
        assert second.json()["shift_status"] == ShiftStatus.FREE

        assert len(_shift_events()) == 1  # не по одному на каждый клик

    def test_client_role_403(self, client, seeded):
        client_tok = register(client, "Мария", "maria@example.com",
                              "+79117770001", "client")["access_token"]
        r = client.post("/v1/couriers/shift/start", headers=bearer(client_tok))
        assert r.status_code == 403

    def test_no_profile_403(self, client, seeded):
        no_profile = register(client, "Олег", "oleg@example.com",
                              "+79117770003", "courier")["access_token"]
        r = client.post("/v1/couriers/shift/start", headers=bearer(no_profile))
        assert r.status_code == 403

    def test_no_token_401(self, client, seeded):
        r = client.post("/v1/couriers/shift/start")
        assert r.status_code == 401


class TestEndShift:
    def test_sets_off_in_db_and_publishes_event(self, client, seeded):
        # Сначала выходим на смену — потом закрываем.
        client.post("/v1/couriers/shift/start",
                    headers=bearer(seeded["courier"]["access_token"]))

        r = client.post("/v1/couriers/shift/end",
                        headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 200, r.text
        assert r.json()["shift_status"] == ShiftStatus.OFF

        row = _courier_row(seeded["profile_id"])
        assert row.shift_status == ShiftStatus.OFF

        # Два события: shift_changed(free) от start и shift_changed(off) от end.
        events = _shift_events()
        assert [e.payload["payload"]["shift_status"] for e in events] == ["free", "off"]

    def test_idempotent_no_spam(self, client, seeded):
        seed_free = register(client, "Пётр", "petr@example.com",
                             "+79119876543", "courier")
        uid = user_id_of(seed_free["access_token"])
        profile_id = seed_courier_profile(uid, shift="free")

        first = client.post("/v1/couriers/shift/end", headers=bearer(seed_free["access_token"]))
        second = client.post("/v1/couriers/shift/end", headers=bearer(seed_free["access_token"]))
        assert first.status_code == 200
        assert second.status_code == 200

        row = _courier_row(profile_id)
        assert row.shift_status == ShiftStatus.OFF
        # одно событие на один реальный переход free → off
        mine = [
            row for row in _shift_events()
            if row.payload["payload"]["courier_id"] == profile_id
        ]
        assert len(mine) == 1
