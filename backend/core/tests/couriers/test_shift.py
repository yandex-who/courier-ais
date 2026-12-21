"""Смены курьера (ревью, пункт 2 + задача 9 плана + репорт Макара):
shift/start|end меняют shift_status в БД и публикуют courier.shift_changed
одной транзакцией; GET /v1/couriers/shift показывает текущую смену со
счётчиком.

До этого эндпойнты были заглушками: статус в БД не менялся, автоназначение
не имело кандидатов (shift_status по умолчанию off). Здесь проверяем:
- изменение статуса в БД (а не только в ответе);
- событие courier.shift_changed в outbox с контрактными полями;
- идемпотентность: повторный вызов без смены статуса — 200 без события;
- 403 для роли не courier, для курьера без профиля (легаси) и для
  неотклонённой заявки ('pending' — репорт Паши: раньше все курьерские
  запросы падали с малопонятным «Courier profile not found»);
- shift/end с активными заказами — 200 + ending (репорт Макара: прежний
  409 active_orders_exist не выпускал курьера с непрерывным потоком
  заказов, а dispatch продолжал назначать новые): заказы остаются за
  курьером, новых не назначается, и когда последний заказ закрыт — ядро
  само переводит курьера в off;
- счётчик active_orders в ответах start/end/GET (экран смены в мобилке);
- пересчёт free→busy при заполнении лимита (задача 9).
"""
from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from common.enums import ShiftStatus
from common.event_models import CourierShiftChanged, EventEnvelope

from tests.orders.conftest import (
    bearer,
    db_snapshot,
    drop_courier_profile,
    register,
    seed_courier_profile,
    seed_order,
    user_id_of,
)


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


def _my_shift_events(profile_id: int):
    """shift-события одного курьера по порядку записи в outbox."""
    return [
        row for row in _shift_events()
        if row.payload["payload"]["courier_id"] == profile_id
    ]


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

    def test_start_returns_counters(self, client, seeded):
        """Счётчик заказов в ответе (задача 6 у Паши: статус + счётчик из
        ответа): назначенный заказ считается, лимит виден."""
        maria = register(client, "Мария", "maria@example.com",
                         "+79117770001", "client")
        seed_order(client_id=user_id_of(maria["access_token"]),
                   courier_id=seeded["profile_id"], status="assigned")

        r = client.post("/v1/couriers/shift/start",
                        headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 200
        body = r.json()
        assert body["active_orders"] == 1
        assert body["max_active_orders"] == 10  # новый дефолт (миграция 0002)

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

    def test_start_from_ending_returns_to_free(self, client, seeded):
        """shift/start из ending возвращает курьера в free (репорт Макара:
        передумал заканчивать смену — снова кандидат автоназначения)."""
        maria = register(client, "Мария", "maria@example.com",
                         "+79117770001", "client")
        seed_order(client_id=user_id_of(maria["access_token"]),
                   courier_id=seeded["profile_id"], status="assigned")
        r = client.post("/v1/couriers/shift/start",
                        headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 200
        r = client.post("/v1/couriers/shift/end",
                        headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 200
        assert r.json()["shift_status"] == ShiftStatus.ENDING

        r = client.post("/v1/couriers/shift/start",
                        headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 200
        assert r.json()["shift_status"] == ShiftStatus.FREE
        assert _courier_row(seeded["profile_id"]).shift_status == ShiftStatus.FREE

        # события: free (start) → ending (end) → free (второй start)
        assert [e.payload["payload"]["shift_status"]
                for e in _my_shift_events(seeded["profile_id"])] == ["free", "ending", "free"]

    def test_start_from_ending_with_full_limit_returns_busy(self, client, seeded):
        """Контракт start: при полном лимите ответ/БД — busy, а не free.
        Сценарий ending → start с полным лимитом не должен показывать
        курьеру «Свободен» (и будить dispatch как свободного кандидата)."""
        maria = register(client, "Мария", "maria@example.com",
                         "+79117770001", "client")
        maria_uid = user_id_of(maria["access_token"])
        _set_max_active(seeded["profile_id"], 1)
        tok = bearer(seeded["courier"]["access_token"])
        client.post("/v1/couriers/shift/start", headers=tok)

        oid = seed_order(client_id=maria_uid, courier_id=None, status="created")
        r = client.post(f"/internal/orders/{oid}/assign",
                        json={"courier_id": seeded["profile_id"],
                              "initiator": "system"})
        assert r.status_code == 200, r.text
        assert _courier_row(seeded["profile_id"]).shift_status == ShiftStatus.BUSY

        r = client.post("/v1/couriers/shift/end", headers=tok)
        assert r.status_code == 200
        assert r.json()["shift_status"] == ShiftStatus.ENDING

        r = client.post("/v1/couriers/shift/start", headers=tok)
        assert r.status_code == 200, r.text
        assert r.json()["shift_status"] == ShiftStatus.BUSY
        assert _courier_row(seeded["profile_id"]).shift_status == ShiftStatus.BUSY

        assert [e.payload["payload"]["shift_status"]
                for e in _my_shift_events(seeded["profile_id"])] == [
                    "free", "busy", "ending", "busy",
                ]

    def test_client_role_403(self, client, seeded):
        client_tok = register(client, "Мария", "maria@example.com",
                              "+79117770001", "client")["access_token"]
        r = client.post("/v1/couriers/shift/start", headers=bearer(client_tok))
        assert r.status_code == 403

    def test_pending_courier_403_not_approved(self, client, seeded):
        """Репорт Паши: свежая заявка ('pending', профиль уже есть) на
        курьерские роуты не попадает — 403 с точной причиной, а не
        «Courier profile not found». Логин при этом разрешён (экран
        «Заявка на рассмотрении» строится по /v1/auth/me)."""
        novik = register(client, "Новик", "novik@example.com",
                         "+79117777009", "courier")
        me = client.get("/v1/auth/me", headers=bearer(novik["access_token"]))
        assert me.json()["status"] == "pending"

        r = client.post("/v1/couriers/shift/start",
                        headers=bearer(novik["access_token"]))
        assert r.status_code == 403
        detail = r.json()["detail"]
        assert "not approved" in detail
        assert "pending" in detail

    def test_no_profile_403(self, client, seeded):
        """Легаси-курьер без профиля (создан до правки регистрации) со
        старым токеном (без courier_id claim): прежний 403 «Courier
        profile not found» сохраняется — DB-fallback профиль не находит."""
        from app.config import ACCESS_TTL_MINUTES, JWT_SECRET
        from common.security import create_access_token

        oleg = register(client, "Олег", "oleg@example.com",
                       "+79117770003", "courier")["access_token"]
        oleg_uid = user_id_of(oleg)
        drop_courier_profile(oleg_uid)
        legacy = create_access_token(oleg_uid, "courier", JWT_SECRET,
                                     ttl_minutes=ACCESS_TTL_MINUTES)
        r = client.post("/v1/couriers/shift/start", headers=bearer(legacy))
        assert r.status_code == 403
        assert r.json()["detail"] == "Courier profile not found"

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

    def test_end_with_active_orders_sets_ending(self, client, seeded):
        """Репорт Макара: shift/end с активными заказами больше не 409, а
        200 + ending — заказы остаются за курьером, новых не назначается;
        смена закроется сама, когда последний заказ доставлен/отменён/снят."""
        maria = register(client, "Мария", "maria@example.com",
                         "+79117770001", "client")
        client.post("/v1/couriers/shift/start",
                    headers=bearer(seeded["courier"]["access_token"]))
        oid = seed_order(client_id=user_id_of(maria["access_token"]),
                        courier_id=seeded["profile_id"], status="in_transit")

        r = client.post("/v1/couriers/shift/end",
                        headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["shift_status"] == ShiftStatus.ENDING
        assert body["active_orders"] == 1
        assert body["ended_at"] is not None

        # Статус реально в БД; события: free (start), ending (end).
        row = _courier_row(seeded["profile_id"])
        assert row.shift_status == ShiftStatus.ENDING
        assert [e.payload["payload"]["shift_status"]
                for e in _my_shift_events(seeded["profile_id"])] == ["free", "ending"]

        # Заказ остался за курьером.
        from app.db.session import AsyncSessionLocal
        from app.db import models

        async def order_row():
            async with AsyncSessionLocal() as s:
                return await s.get(models.Order, oid)

        assert asyncio.run(order_row()).courier_id == seeded["profile_id"]

    def test_ending_auto_off_after_last_order(self, client, seeded):
        """Ключевая часть репорта Макара: пока у ending-курьера есть
        активные заказы, смена не закрывается; последний заказ закрыт —
        ядро само переводит курьера в off (событием), без повторного
        нажатия shift/end. Полный цикл: назначение заполняет лимит (busy),
        end ставит ending, «Доставлен» запускает пересчёт ending→off."""
        maria = register(client, "Мария", "maria@example.com",
                         "+79117770001", "client")
        maria_uid = user_id_of(maria["access_token"])
        # Лимит 1: назначение заполнит его и сделает курьера busy.
        _set_max_active(seeded["profile_id"], 1)
        client.post("/v1/couriers/shift/start",
                    headers=bearer(seeded["courier"]["access_token"]))
        oid = seed_order(client_id=maria_uid, courier_id=None, status="created")
        r = client.post(f"/internal/orders/{oid}/assign",
                        json={"courier_id": seeded["profile_id"],
                              "initiator": "system"})
        assert r.status_code == 200, r.text
        assert _courier_row(seeded["profile_id"]).shift_status == ShiftStatus.BUSY

        # Закрываем смену «доездом»: заказ ещё везём — ending.
        r = client.post("/v1/couriers/shift/end",
                        headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 200
        assert r.json()["shift_status"] == ShiftStatus.ENDING

        # Довозим: пересчёт при «Доставлен» закрывает смену сам (ending→off).
        tok = bearer(seeded["courier"]["access_token"])
        for target in ("picked_up", "in_transit", "delivered"):
            r = client.post(f"/v1/couriers/orders/{oid}/status",
                            json={"target_status": target}, headers=tok)
            assert r.status_code == 200, (target, r.text)

        assert _courier_row(seeded["profile_id"]).shift_status == ShiftStatus.OFF
        # События: free (start), busy (лимит полон), ending (end),
        # off (пересчёт после «Доставлен»).
        assert [e.payload["payload"]["shift_status"]
                for e in _my_shift_events(seeded["profile_id"])] == [
                    "free", "busy", "ending", "off",
                ]

        # После авто-закрытия курьер не возвращается в кандидаты.
        ids = [i["courier_id"] for i in
               client.get("/internal/couriers/available").json()]
        assert seeded["profile_id"] not in ids

    def test_ending_courier_not_available_for_assignment(self, client, seeded):
        """ending-курьер не получает новые заказы: его нет в /available,
        а прямой assign даёт 409 courier_off_shift (защита от гонки
        «курьер ушёл в ending между /available и /assign»)."""
        maria = register(client, "Мария", "maria@example.com",
                         "+79117770001", "client")
        maria_uid = user_id_of(maria["access_token"])
        _set_max_active(seeded["profile_id"], 3)
        client.post("/v1/couriers/shift/start",
                    headers=bearer(seeded["courier"]["access_token"]))
        first = seed_order(client_id=maria_uid, courier_id=None, status="created")
        r = client.post(f"/internal/orders/{first}/assign",
                        json={"courier_id": seeded["profile_id"],
                              "initiator": "system"})
        assert r.status_code == 200, r.text

        r = client.post("/v1/couriers/shift/end",
                        headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 200
        assert r.json()["shift_status"] == ShiftStatus.ENDING

        # В кандидатах автоназначения ending-курьера нет.
        ids = [i["courier_id"] for i in
               client.get("/internal/couriers/available").json()]
        assert seeded["profile_id"] not in ids

        # И прямой assign нового заказа ending-курьеру отклоняется.
        second = seed_order(client_id=maria_uid, courier_id=None, status="created")
        r = client.post(f"/internal/orders/{second}/assign",
                        json={"courier_id": seeded["profile_id"],
                              "initiator": "system"})
        assert r.status_code == 409, r.text
        body = r.json()
        assert body["code"] == "courier_off_shift"
        assert body["reason"] == "Courier is off shift"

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

    def test_ending_idempotent_no_spam(self, client, seeded):
        """Повторный end в статусе ending — 200 без второго события."""
        maria = register(client, "Мария", "maria@example.com",
                         "+79117770001", "client")
        seed_order(client_id=user_id_of(maria["access_token"]),
                   courier_id=seeded["profile_id"], status="assigned")
        client.post("/v1/couriers/shift/start",
                    headers=bearer(seeded["courier"]["access_token"]))

        first = client.post("/v1/couriers/shift/end",
                            headers=bearer(seeded["courier"]["access_token"]))
        second = client.post("/v1/couriers/shift/end",
                             headers=bearer(seeded["courier"]["access_token"]))
        assert first.status_code == 200
        assert second.status_code == 200
        assert second.json()["shift_status"] == ShiftStatus.ENDING
        assert _courier_row(seeded["profile_id"]).shift_status == ShiftStatus.ENDING

        # один переход free → ending — одно событие
        assert [e.payload["payload"]["shift_status"]
                for e in _my_shift_events(seeded["profile_id"])] == ["free", "ending"]


class TestGetShift:
    """GET /v1/couriers/shift — восстановление состояния экрана смены."""

    def test_off_before_start(self, client, seeded):
        r = client.get("/v1/couriers/shift",
                       headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["shift_status"] == ShiftStatus.OFF
        assert body["active_orders"] == 0
        assert body["max_active_orders"] == 10

    def test_free_with_orders_after_start(self, client, seeded):
        maria = register(client, "Мария", "maria@example.com",
                         "+79117770001", "client")
        client.post("/v1/couriers/shift/start",
                    headers=bearer(seeded["courier"]["access_token"]))
        seed_order(client_id=user_id_of(maria["access_token"]),
                   courier_id=seeded["profile_id"], status="assigned")

        r = client.get("/v1/couriers/shift",
                       headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 200
        body = r.json()
        assert body["shift_status"] == ShiftStatus.FREE
        assert body["active_orders"] == 1

    def test_ending_visible_with_counter(self, client, seeded):
        """Экран смены видит ending и счётчик «сколько довозить» —
        восстановление состояния после перезапуска приложения."""
        maria = register(client, "Мария", "maria@example.com",
                         "+79117770001", "client")
        client.post("/v1/couriers/shift/start",
                    headers=bearer(seeded["courier"]["access_token"]))
        seed_order(client_id=user_id_of(maria["access_token"]),
                   courier_id=seeded["profile_id"], status="picked_up")
        client.post("/v1/couriers/shift/end",
                    headers=bearer(seeded["courier"]["access_token"]))

        r = client.get("/v1/couriers/shift",
                       headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 200
        body = r.json()
        assert body["shift_status"] == ShiftStatus.ENDING
        assert body["active_orders"] == 1

    def test_no_token_401(self, client, seeded):
        r = client.get("/v1/couriers/shift")
        assert r.status_code == 401

    def test_client_role_403(self, client, seeded):
        client_tok = register(client, "Мария", "maria@example.com",
                              "+79117770001", "client")["access_token"]
        r = client.get("/v1/couriers/shift", headers=bearer(client_tok))
        assert r.status_code == 403


class TestShiftRecalcByLimit:
    """Задача 9: free/busy пересчитывается по лимиту активных заказов.

    Смена считается из счётчика: назначение, заполнившее лимит, переводит
    курьера в busy (событием) той же транзакции; освобождение слота
    (доставка/отказ/отмена) — обратно в free. off пересчёт не трогает,
    ending — только в off (после последнего заказа, см. тесты выше).
    """

    def test_assign_fills_limit_sets_busy(self, client, seeded):
        """Лимит 1: назначение через /internal/orders/{id}/assign переводит
        курьера free → busy + courier.shift_changed, и он выпадает из
        /internal/couriers/available (свободного лимита нет)."""
        maria = register(client, "Мария", "maria@example.com",
                         "+79117770001", "client")
        maria_uid = user_id_of(maria["access_token"])
        # Лимит 1: одно назначение его заполнит.
        _set_max_active(seeded["profile_id"], 1)
        client.post("/v1/couriers/shift/start",
                    headers=bearer(seeded["courier"]["access_token"]))
        oid = seed_order(client_id=maria_uid)

        r = client.post(f"/internal/orders/{oid}/assign",
                        json={"courier_id": seeded["profile_id"],
                              "initiator": "system"})
        assert r.status_code == 200, r.text

        row = _courier_row(seeded["profile_id"])
        assert row.shift_status == ShiftStatus.BUSY

        # События: free (start) и busy (пересчёт) — ровно два.
        mine = [e for e in _shift_events()
                if e.payload["payload"]["courier_id"] == seeded["profile_id"]]
        assert [e.payload["payload"]["shift_status"] for e in mine] == ["free", "busy"]

        # Лимит полон → в кандидатах автоназначения курьера больше нет.
        ids = [i["courier_id"] for i in
               client.get("/internal/couriers/available").json()]
        assert seeded["profile_id"] not in ids

    def test_deliver_frees_slot_back_to_free(self, client, seeded):
        """Доставка освобождает слот: busy → free + событие, курьер снова
        кандидат (полный цикл «занят → освободился»).

        Назначение — через /internal/orders/{id}/assign: только оно
        заполняет лимит и переводит курьера в busy (сидирование заказа
        напрямую ORM пересчёт не запускает — это факт БД, не событие).
        Дальше — полный цикл статусов до «Доставлен».
        """
        maria = register(client, "Мария", "maria@example.com",
                         "+79117770001", "client")
        maria_uid = user_id_of(maria["access_token"])
        _set_max_active(seeded["profile_id"], 1)
        client.post("/v1/couriers/shift/start",
                    headers=bearer(seeded["courier"]["access_token"]))
        oid = seed_order(client_id=maria_uid)
        r = client.post(f"/internal/orders/{oid}/assign",
                        json={"courier_id": seeded["profile_id"],
                              "initiator": "system"})
        assert r.status_code == 200, r.text
        # Назначение заполнило лимит — курьер busy.
        row = _courier_row(seeded["profile_id"])
        assert row.shift_status == ShiftStatus.BUSY

        tok = bearer(seeded["courier"]["access_token"])
        for target in ("picked_up", "in_transit", "delivered"):
            r = client.post(f"/v1/couriers/orders/{oid}/status",
                            json={"target_status": target}, headers=tok)
            assert r.status_code == 200, (target, r.text)

        row = _courier_row(seeded["profile_id"])
        assert row.shift_status == ShiftStatus.FREE

        mine = [e for e in _shift_events()
                if e.payload["payload"]["courier_id"] == seeded["profile_id"]]
        assert [e.payload["payload"]["shift_status"] for e in mine] == ["free", "busy", "free"]

        ids = [i["courier_id"] for i in
               client.get("/internal/couriers/available").json()]
        assert seeded["profile_id"] in ids

    def test_off_courier_stays_off_after_direct_assign(self, client, seeded):
        """off — «запертый» статус: пересчёт его не меняет.

        Назначение off-курьеру через /internal/assign само отклоняется
        (409 courier_off_shift — защита от гонки с /available), поэтому
        сценарий «прямое назначение админом off-курьеру» моделируется
        сидированием заказа на off-профиль: пересчёт при статуса-переходах
        не должен «открыть» смену задним числом.
        """
        maria = register(client, "Мария", "maria@example.com",
                         "+79117770001", "client")
        # off-профиль с уже назначенным заказом (как после админского
        # ручного назначения до ухода со смены — заказ остаётся везтись).
        oid = seed_order(client_id=user_id_of(maria["access_token"]),
                         courier_id=seeded["profile_id"], status="assigned")

        tok = bearer(seeded["courier"]["access_token"])
        for target in ("picked_up", "in_transit", "delivered"):
            r = client.post(f"/v1/couriers/orders/{oid}/status",
                            json={"target_status": target}, headers=tok)
            assert r.status_code == 200, (target, r.text)

        row = _courier_row(seeded["profile_id"])
        assert row.shift_status == ShiftStatus.OFF
        # Ни одного shift-события: смена не менялась (off «заперт»).
        assert _shift_events() == []

    def test_refuse_frees_busy_courier(self, client, seeded):
        """Отказ курьера освобождает слот: busy → free (событие), заказ
        возвращается в очередь назначений.

        Назначение — через /internal/assign (только оно заполняет лимит
        и делает курьера busy), затем отказ — слот освобождается.
        """
        maria = register(client, "Мария", "maria@example.com",
                         "+79117770001", "client")
        maria_uid = user_id_of(maria["access_token"])
        _set_max_active(seeded["profile_id"], 1)
        client.post("/v1/couriers/shift/start",
                    headers=bearer(seeded["courier"]["access_token"]))
        oid = seed_order(client_id=maria_uid)
        r = client.post(f"/internal/orders/{oid}/assign",
                        json={"courier_id": seeded["profile_id"],
                              "initiator": "system"})
        assert r.status_code == 200, r.text
        row = _courier_row(seeded["profile_id"])
        assert row.shift_status == ShiftStatus.BUSY  # лимит полон

        r = client.post(f"/v1/couriers/orders/{oid}/refuse",
                        json={"reason": "Не успеваю"},
                        headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 200, r.text

        row = _courier_row(seeded["profile_id"])
        assert row.shift_status == ShiftStatus.FREE
        mine = [e for e in _shift_events()
                if e.payload["payload"]["courier_id"] == seeded["profile_id"]]
        assert [e.payload["payload"]["shift_status"] for e in mine] == ["free", "busy", "free"]

    def test_refuse_closes_ending_shift(self, client, seeded):
        """Отказ — тоже способ закрыть ending-смену: курьер «заканчивает»
        с одним назначенным заказом, отказывается от него до забора —
        активных не остаётся, пересчёт переводит в off (репорт Макара:
        «когда активных заказов не остаётся (доставлен, отменён, отказ),
        core сам переводит в off»)."""
        maria = register(client, "Мария", "maria@example.com",
                         "+79117770001", "client")
        maria_uid = user_id_of(maria["access_token"])
        _set_max_active(seeded["profile_id"], 1)
        client.post("/v1/couriers/shift/start",
                    headers=bearer(seeded["courier"]["access_token"]))
        oid = seed_order(client_id=maria_uid)
        r = client.post(f"/internal/orders/{oid}/assign",
                        json={"courier_id": seeded["profile_id"],
                              "initiator": "system"})
        assert r.status_code == 200, r.text

        r = client.post("/v1/couriers/shift/end",
                        headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 200
        assert r.json()["shift_status"] == ShiftStatus.ENDING

        r = client.post(f"/v1/couriers/orders/{oid}/refuse",
                        json={"reason": "Смена закончилась"},
                        headers=bearer(seeded["courier"]["access_token"]))
        assert r.status_code == 200, r.text

        # Активных заказов больше нет — смена закрылась сама.
        assert _courier_row(seeded["profile_id"]).shift_status == ShiftStatus.OFF
        assert [e.payload["payload"]["shift_status"]
                for e in _my_shift_events(seeded["profile_id"])] == [
                    "free", "busy", "ending", "off",
                ]


def _set_max_active(courier_id: int, value: int) -> None:
    """Поменять лимит активных заказов курьера прямо в БД (админ M5)."""
    async def run():
        from sqlalchemy import update

        from app.db import models
        from app.db.session import AsyncSessionLocal

        async with AsyncSessionLocal() as s:
            await s.execute(
                update(models.Courier)
                .where(models.Courier.id == courier_id)
                .values(max_active_orders=value)
            )
            await s.commit()

    asyncio.run(run())
