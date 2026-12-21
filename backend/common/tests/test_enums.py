"""Юнит-тесты common.enums: значения контракта совпадают со схемой PostgreSQL.

Enum-типы в БД (alembic/versions/0001_create_core_schema.py) и claim role в
JWT используют строковые значения; менять их нельзя, не сломав совместимость
между сервисами и уже выпущенными токенами.
"""
import json

from common.enums import Initiator, OrderStatus, Role, ShiftStatus


class TestRoleContract:
    def test_role_values(self):
        assert {r.value for r in Role} == {"client", "courier", "admin"}

    def test_role_is_str_enum(self):
        # str-Enum: значение сериализуется в JSON без .value и сравнивается
        # с обычной строкой — на этом держится claim `role` в JWT.
        assert Role.COURIER == "courier"
        assert json.dumps(Role.CLIENT.value) == '"client"'


class TestOrderStatusContract:
    def test_all_statuses(self):
        assert [s.value for s in OrderStatus] == [
            "created",
            "assigned",
            "picked_up",
            "in_transit",
            "delivered",
            "cancelled",
        ]

    def test_statuses_unique(self):
        values = [s.value for s in OrderStatus]
        assert len(values) == len(set(values))


class TestShiftStatusContract:
    def test_all_shift_statuses(self):
        # ending — «заканчивает смену» (репорт Макара): курьер довозит
        # активные заказы, новых не получает; см. shift_rules.resolve_shift_status.
        assert {s.value for s in ShiftStatus} == {"free", "busy", "ending", "off"}


class TestInitiatorContract:
    def test_all_initiators(self):
        # Initiator шире Role: события в status_history пишет и партнёр,
        # и система (например, автоотмена по таймауту).
        assert {i.value for i in Initiator} == {
            "client",
            "courier",
            "admin",
            "partner",
            "system",
        }

    def test_initiator_superset_of_role(self):
        assert {i.value for i in Initiator} >= {r.value for r in Role}
