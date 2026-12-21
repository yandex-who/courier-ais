"""Внутренние ручки /internal/* (соглашение internal-api v0, вызывают
dispatch и tracking). Открыты только внутри docker-сети, из OpenAPI скрыты.

Проверяются: assign (200/409/404, строка блокируется, событие order.assigned),
pending (фильтры НЭ8/ФТ-25, старые первыми), participant (маппинг users.id →
couriers.id, «не участник» — 200), активные заказы курьера.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from common.enums import Initiator, OrderStatus
from common.event_models import EventEnvelope, OrderAssigned, OrderSnapshot

from tests.orders.conftest import (
    db_snapshot,
    drop_courier_profile,
    register,
    seed_courier_profile,
    seed_order,
    user_id_of,
)


@pytest.fixture()
def seeded(client: TestClient):
    maria = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    ivan = register(client, "Иван", "ivan@example.com", "+79111234567", "courier")
    petr = register(client, "Пётр", "petr@example.com", "+79119876543", "courier")
    courier_no_profile = register(client, "Олег", "oleg@example.com", "+79117770003", "courier")
    admin = register(client, "Админ", "admin@example.com", "+79117770002", "admin")

    maria_uid = user_id_of(maria["access_token"])
    ivan_uid = user_id_of(ivan["access_token"])
    petr_uid = user_id_of(petr["access_token"])
    courier_no_profile_uid = user_id_of(courier_no_profile["access_token"])

    # Иван и Пётр — рабочие курьеры (профиль регистрацией + активация).
    ivan_profile = seed_courier_profile(ivan_uid)
    petr_profile = seed_courier_profile(petr_uid)
    # Олег — легаси-курьер без профиля (создан до правки регистрации):
    # профиль, созданный регистрацией, удаляем, как у заявки из старой БД.
    drop_courier_profile(courier_no_profile_uid)

    return {
        "maria": maria, "ivan": ivan, "petr": petr,
        "courier_no_profile": courier_no_profile, "admin": admin,
        "maria_uid": maria_uid, "ivan_uid": ivan_uid, "petr_uid": petr_uid,
        "courier_no_profile_uid": courier_no_profile_uid,
        "ivan_profile": ivan_profile, "petr_profile": petr_profile,
    }


def _assign(client, order_id, courier_id, initiator="system"):
    return client.post(f"/internal/orders/{order_id}/assign",
                       json={"courier_id": courier_id, "initiator": initiator})


class TestAssign:
    def test_assign_created_order(self, client, seeded):
        maria_uid = seeded["maria_uid"]
        oid = seed_order(client_id=maria_uid, status="created")

        r = _assign(client, oid, seeded["ivan_profile"])
        assert r.status_code == 200, r.text
        assert r.json() == {"order_id": oid, "status": "assigned"}

        # Назначение + журнал + событие — одной транзакцией.
        orders, history, outbox = db_snapshot()
        order = next(o for o in orders if o.id == oid)
        assert order.status == OrderStatus.ASSIGNED
        assert order.courier_id == seeded["ivan_profile"]

        h = next(x for x in history if x.order_id == oid)
        assert h.from_status == OrderStatus.CREATED
        assert h.to_status == OrderStatus.ASSIGNED
        assert h.initiator == Initiator.SYSTEM

        assigned = [row for row in outbox if row.event_type == "order.assigned"]
        assert len(assigned) == 1
        payload = EventEnvelope.model_validate(assigned[0].payload).parse()
        assert isinstance(payload, OrderAssigned)
        assert payload.courier_id == seeded["ivan_profile"]
        assert payload.initiator == Initiator.SYSTEM
        assert payload.order.order_id == oid
        assert payload.order.courier_id == seeded["ivan_profile"]
        # обратный маппинг: courier_id — couriers.id, а courier_user_id (для
        # notify) — users.id того же курьера, из couriers.user_id
        # (ivan_uid != ivan_profile: ids в users и couriers — независимые)
        assert payload.order.courier_user_id == seeded["ivan_uid"]

    def test_second_assign_conflicts_409(self, client, seeded):
        """Два подряд назначения: первый — 200, второй видит не-created → 409.

        Это логика из критерия «два параллельных assign — ровно один 200»
        (НЭ7): конкурентность обеспечивает SELECT ... FOR UPDATE на Postgres —
        вторая транзакция ждёт первую и читает уже назначенный заказ. На
        SQLite (эти тесты) диалект молча игнорирует FOR UPDATE, поэтому
        честную гонку тут не воспроизвести — проверяем защиту по статусу.
        """
        oid = seed_order(client_id=seeded["maria_uid"], status="created")
        first = _assign(client, oid, seeded["ivan_profile"])
        assert first.status_code == 200

        second = _assign(client, oid, seeded["petr_profile"])
        assert second.status_code == 409
        body = second.json()
        assert body["code"] == "order_not_assignable"
        assert body["current_status"] == "assigned"
        assert body["reason"] == "Order is not in 'created' status"

        # В базе — назначение только первого курьера, ровно одно событие.
        orders, _, outbox = db_snapshot()
        order = next(o for o in orders if o.id == oid)
        assert order.courier_id == seeded["ivan_profile"]
        assigned = [row for row in outbox if row.event_type == "order.assigned"]
        assert len(assigned) == 1

    @pytest.mark.parametrize("status", ["assigned", "picked_up", "in_transit", "delivered", "cancelled"])
    def test_assign_non_created_409(self, client, seeded, status):
        oid = seed_order(client_id=seeded["maria_uid"], status=status)
        r = _assign(client, oid, seeded["ivan_profile"])
        assert r.status_code == 409
        assert r.json()["current_status"] == status

    def test_assign_missing_order_404(self, client, seeded):
        r = _assign(client, 999999, seeded["ivan_profile"])
        assert r.status_code == 404

    def test_assign_bad_initiator_422(self, client, seeded):
        oid = seed_order(client_id=seeded["maria_uid"], status="created")
        r = _assign(client, oid, seeded["ivan_profile"], initiator="client")
        assert r.status_code == 422


class TestAssignValidations:
    """Ревью, пункт 3: assign валидирует курьера и состояние заказа.

    404 вместо 500 (FK violation), 409 при off-смене/лимите, НЭ8/ФТ-44 для
    initiator=system; отказ не оставляет НИ ОДНОЙ записи (всё до мутации).
    """

    def _no_side_effects(self, oid: int) -> None:
        """Заказ не тронут: статус/курьер прежние, истории и событий нет."""
        orders, history, outbox = db_snapshot()
        order = next(o for o in orders if o.id == oid)
        assert order.status == OrderStatus.CREATED
        assert order.courier_id is None
        assert [h for h in history if h.order_id == oid] == []
        assert list(outbox) == []

    def test_missing_courier_404_not_500(self, client, seeded):
        """FK violation дал бы 500 → GatewayUnavailable → бесконечные ретраи.
        404 NOT_FOUND: dispatch пропускает попытку, обработка не падает."""
        oid = seed_order(client_id=seeded["maria_uid"], status="created")
        r = _assign(client, oid, 999999)
        assert r.status_code == 404
        assert r.json()["detail"] == "Courier not found"
        self._no_side_effects(oid)

    def test_off_shift_courier_409(self, client, seeded):
        """Гонка «курьер ушёл со смены между /available и /assign»: ядро
        проверяет shift_status под блокировкой профиля — 409."""
        sidor = register(client, "Сидор", "sidor@example.com", "+79117777004", "courier")
        sidor_profile = seed_courier_profile(user_id_of(sidor["access_token"]), shift="off")

        oid = seed_order(client_id=seeded["maria_uid"], status="created")
        r = _assign(client, oid, sidor_profile)
        assert r.status_code == 409
        body = r.json()
        assert body["code"] == "courier_off_shift"
        assert body["current_status"] == "created"
        assert body["reason"] == "Courier is off shift"
        self._no_side_effects(oid)

    def test_ending_shift_courier_409(self, client, seeded):
        """Репорт Макара: ending («заканчивает смену») новых заказов не
        получает — валидация assign под блокировкой даёт тот же 409
        courier_off_shift, что и для off (гонка «курьер ушёл в ending
        между /available и /assign» не назначает лишний заказ)."""
        liza = register(client, "Лиза", "liza@example.com", "+79117777006", "courier")
        liza_profile = seed_courier_profile(user_id_of(liza["access_token"]),
                                            shift="ending", max_active=3)
        # У «заканчивающей» есть активный заказ, но и слот свободен (1/3) —
        # единственное, что должно блокировать назначение, это ending.
        seed_order(client_id=seeded["maria_uid"],
                   courier_id=liza_profile, status="in_transit")

        oid = seed_order(client_id=seeded["maria_uid"], status="created")
        r = _assign(client, oid, liza_profile)
        assert r.status_code == 409
        body = r.json()
        assert body["code"] == "courier_off_shift"
        assert body["current_status"] == "created"
        assert body["reason"] == "Courier is off shift"
        self._no_side_effects(oid)

    def test_courier_limit_reached_409(self, client, seeded):
        """Гонка «курьер набрал лимит между /available и /assign»: 409."""
        gosha = register(client, "Гоша", "gosha@example.com", "+79117777005", "courier")
        gosha_profile = seed_courier_profile(user_id_of(gosha["access_token"]),
                                              shift="free", max_active=1)
        seed_order(client_id=seeded["maria_uid"],
                   courier_id=gosha_profile, status="assigned")  # лимит 1/1 полон

        oid = seed_order(client_id=seeded["maria_uid"], status="created")
        r = _assign(client, oid, gosha_profile)
        assert r.status_code == 409
        body = r.json()
        assert body["code"] == "courier_limit_reached"
        assert body["current_status"] == "created"
        assert "1 active orders (max 1)" in body["reason"]
        self._no_side_effects(oid)

    @pytest.mark.parametrize("flag", ["is_test", "auto_assign_disabled"])
    def test_system_rejected_for_test_and_disabled(self, client, seeded, flag):
        """НЭ8/ФТ-44: is_test и auto_assign_disabled не попадают в
        автоназначение (system) — вторая линия защиты после фильтра pending."""
        oid = seed_order(client_id=seeded["maria_uid"], status="created", **{flag: True})
        r = _assign(client, oid, seeded["ivan_profile"])
        assert r.status_code == 409
        body = r.json()
        assert body["code"] == "order_not_assignable"
        assert body["reason"] == "Order is not auto-assignable (is_test or auto_assign_disabled)"
        self._no_side_effects(oid)

    @pytest.mark.parametrize("flag", ["is_test", "auto_assign_disabled"])
    def test_admin_still_assigns_test_and_disabled(self, client, seeded, flag):
        """Ручное переназначение админом — можно и для таких заказов
        (ограничение только на автоназначение)."""
        oid = seed_order(client_id=seeded["maria_uid"], status="created", **{flag: True})
        r = _assign(client, oid, seeded["ivan_profile"], initiator="admin")
        assert r.status_code == 200
        orders, _, outbox = db_snapshot()
        order = next(o for o in orders if o.id == oid)
        assert order.status == OrderStatus.ASSIGNED
        assert len([row for row in outbox if row.event_type == "order.assigned"]) == 1

    def test_assign_below_limit_still_ok(self, client, seeded):
        """Валидации не мешают штатному назначению: курьер на смене,
        один активный заказ при лимите 10 — второй назначается."""
        seed_order(client_id=seeded["maria_uid"],
                   courier_id=seeded["ivan_profile"], status="assigned")
        oid = seed_order(client_id=seeded["maria_uid"], status="created")
        r = _assign(client, oid, seeded["ivan_profile"])
        assert r.status_code == 200
        orders, _, _ = db_snapshot()
        order = next(o for o in orders if o.id == oid)
        assert order.courier_id == seeded["ivan_profile"]


class TestPending:
    def test_only_created_non_test_auto(self, client, seeded):
        uid = seeded["maria_uid"]
        old = seed_order(client_id=uid, status="created")     # подойдёт
        seed_order(client_id=uid, status="created", is_test=True)  # НЭ8 — нет
        seed_order(client_id=uid, status="created", auto_assign_disabled=True)  # НЭ7 — нет
        seed_order(client_id=uid, status="assigned")          # уже назначен — нет
        seed_order(client_id=uid, status="cancelled")         # отменён — нет

        r = client.get("/internal/orders/pending")
        assert r.status_code == 200
        snaps = r.json()
        assert [s["order_id"] for s in snaps] == [old]
        assert snaps[0]["status"] == "created"
        assert snaps[0]["source"] == "client"

    def test_oldest_first_and_limit(self, client, seeded):
        uid = seeded["maria_uid"]
        first = seed_order(client_id=uid, status="created")
        second = seed_order(client_id=uid, status="created")

        r_all = client.get("/internal/orders/pending")
        ids = [s["order_id"] for s in r_all.json()]
        assert ids == [first, second]  # FIFO по возрасту (ФТ-25)

        r_one = client.get("/internal/orders/pending?limit=1")
        assert [s["order_id"] for s in r_one.json()] == [first]

    def test_snapshot_contract_fields(self, client, seeded):
        uid = seeded["maria_uid"]
        seed_order(client_id=uid, status="created")
        snap = client.get("/internal/orders/pending").json()[0]
        assert set(snap.keys()) == set(OrderSnapshot.model_fields.keys())
        assert snap["pickup"]["text"] == "Лиговский пр., д. 50"
        assert snap["recipient_phone"] == "+79112345678"
        assert snap["courier_user_id"] is None  # курьер не назначен


class TestParticipant:
    def test_client_owner_is_participant(self, client, seeded):
        oid = seed_order(client_id=seeded["maria_uid"], status="in_transit")
        r = client.get(f"/internal/orders/{oid}/participant",
                       params={"user_id": seeded["maria_uid"], "role": "client"})
        assert r.status_code == 200
        body = r.json()
        assert body["is_participant"] is True
        assert body["status"] == "in_transit"

    def test_client_other_is_not(self, client, seeded):
        oid = seed_order(client_id=seeded["maria_uid"], status="created")
        r = client.get(f"/internal/orders/{oid}/participant",
                       params={"user_id": 999999, "role": "client"})
        assert r.status_code == 200
        assert r.json()["is_participant"] is False  # штатный ответ, не 403

    def test_courier_mapping_user_id_to_profile(self, client, seeded):
        """user_id — users.id, а orders.courier_id — couriers.id: ядро
        резолвит профиль и сравнивает уже с ним (правило соглашения)."""
        oid = seed_order(client_id=seeded["maria_uid"],
                         courier_id=seeded["ivan_profile"], status="assigned")
        r = client.get(f"/internal/orders/{oid}/participant",
                       params={"user_id": seeded["ivan_uid"], "role": "courier"})
        assert r.status_code == 200
        body = r.json()
        assert body["is_participant"] is True
        assert body["courier_id"] == seeded["ivan_profile"]  # couriers.id

    def test_courier_without_profile_not_participant(self, client, seeded):
        oid = seed_order(client_id=seeded["maria_uid"],
                         courier_id=seeded["ivan_profile"], status="assigned")
        r = client.get(f"/internal/orders/{oid}/participant",
                       params={"user_id": seeded["courier_no_profile_uid"], "role": "courier"})
        assert r.status_code == 200
        assert r.json()["is_participant"] is False

    def test_admin_always_participant(self, client, seeded):
        admin_uid = user_id_of(seeded["admin"]["access_token"])
        oid = seed_order(client_id=seeded["maria_uid"], status="created")
        r = client.get(f"/internal/orders/{oid}/participant",
                       params={"user_id": admin_uid, "role": "admin"})
        assert r.status_code == 200
        assert r.json()["is_participant"] is True

    def test_partner_order_client_role_not_participant(self, client, seeded):
        """Партнёрский заказ: client_id NULL — для роли client это false, не 404."""
        oid = seed_order(client_id=None, partner_id=5, status="created")
        r = client.get(f"/internal/orders/{oid}/participant",
                       params={"user_id": seeded["maria_uid"], "role": "client"})
        assert r.status_code == 200
        assert r.json()["is_participant"] is False

    def test_unassigned_order_courier_role_false(self, client, seeded):
        oid = seed_order(client_id=seeded["maria_uid"], status="created")
        r = client.get(f"/internal/orders/{oid}/participant",
                       params={"user_id": seeded["ivan_uid"], "role": "courier"})
        assert r.status_code == 200
        body = r.json()
        assert body["is_participant"] is False
        assert body["courier_id"] is None

    def test_bad_role_422(self, client, seeded):
        oid = seed_order(client_id=seeded["maria_uid"], status="created")
        r = client.get(f"/internal/orders/{oid}/participant",
                       params={"user_id": 1, "role": "partner"})
        assert r.status_code == 422

    def test_missing_order_404(self, client, seeded):
        r = client.get("/internal/orders/999999/participant",
                       params={"user_id": 1, "role": "client"})
        assert r.status_code == 404


class TestCourierActiveOrders:
    def test_only_active_of_this_courier(self, client, seeded):
        oid1 = seed_order(client_id=seeded["maria_uid"],
                          courier_id=seeded["ivan_profile"], status="assigned")
        oid2 = seed_order(client_id=seeded["maria_uid"],
                          courier_id=seeded["ivan_profile"], status="in_transit")
        seed_order(client_id=seeded["maria_uid"],
                   courier_id=seeded["ivan_profile"], status="delivered")  # скрыт
        seed_order(client_id=seeded["maria_uid"],
                   courier_id=seeded["petr_profile"], status="assigned")   # чужой

        r = client.get(f"/internal/couriers/{seeded['ivan_profile']}/orders/active")
        assert r.status_code == 200
        ids = [s["order_id"] for s in r.json()]
        assert sorted(ids) == sorted([oid1, oid2])
        for s in r.json():
            assert s["courier_id"] == seeded["ivan_profile"]
            # users.id курьера в каждом снимке — для notify
            assert s["courier_user_id"] == seeded["ivan_uid"]
            assert s["status"] in ("assigned", "in_transit")

    def test_empty_list_for_unknown_courier(self, client, seeded):
        """Профиля (999999) нет: пустой список без ошибок."""
        r = client.get("/internal/couriers/999999/orders/active")
        assert r.status_code == 200
        assert r.json() == []
