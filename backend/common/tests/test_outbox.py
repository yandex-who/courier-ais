"""Юнит-тесты common.outbox: mixin таблицы outbox_events и run_forever.

Mixin описывает единый набор колонок outbox-паттерна для всех сервисов.
Здесь проверяем сам контракт колонок: имена, nullability, defaults —
таблица собирается декларативно в один Registry с Base сервиса.

run_forever (ревью): исключения из run_once ВЫХОДЯТ наружу — их ловит
reconnect-цикл сервиса-продьюсера и пересоздаёт подключение (раньше
ошибки глотались внутри цикла, и релей вечно висел на мёртвом канале).
"""
import asyncio
import uuid
from datetime import datetime

import pytest

sqlalchemy = pytest.importorskip("sqlalchemy")

from sqlalchemy.orm import DeclarativeBase  # noqa: E402

from common.outbox import OutboxEventMixin, OutboxRelay  # noqa: E402


class _Base(DeclarativeBase):
    pass


class _Outbox(_Base, OutboxEventMixin):
    __tablename__ = "outbox_events"


@pytest.fixture(scope="module")
def table():
    return _Outbox.__table__


class TestOutboxColumns:
    def test_table_name(self, table):
        assert table.name == "outbox_events"

    def test_columns_present(self, table):
        assert set(table.columns.keys()) == {
            "id",
            "event_id",
            "event_type",
            "payload",
            "created_at",
            "published_at",
        }

    def test_pk_is_id(self, table):
        assert table.primary_key.columns.keys() == ["id"]

    def test_event_type_length(self, table):
        # String(64): тип события — короткая строка контракта.
        assert table.columns["event_type"].nullable is False
        assert table.columns["event_type"].type.length == 64

    def test_published_at_nullable(self, table):
        # published_at заполняется после отправки в брокер; до этого NULL.
        assert table.columns["published_at"].nullable is True

    def test_event_id_default_is_uuid4(self, table):
        col = table.columns["event_id"]
        assert col.nullable is False
        default = col.default
        assert default is not None
        assert default.is_callable is True
        # Default callable выдаёт uuid4.
        value = default.arg(None)
        assert isinstance(value, uuid.UUID)
        assert value.version == 4

    def test_created_at_server_default(self, table):
        col = table.columns["created_at"]
        assert col.nullable is False
        assert col.server_default is not None

    def test_mixin_multiple_tables(self):
        # declared_attr: каждый сервис получает СВОИ объекты колонок,
        # два наследника не конфликтуют метаданными.
        class _Second(_Base, OutboxEventMixin):
            __tablename__ = "outbox_events_2"

        assert set(_Second.__table__.columns.keys()) == set(
            _Outbox.__table__.columns.keys()
        )


class TestOutboxRoundtrip:
    def test_full_row_assignable(self, table):
        # Смоук: все колонки принимают значения контракта.
        row = _Outbox(
            event_type="order.created",
            payload={"order_id": 1},
        )
        assert row.event_type == "order.created"
        assert row.payload == {"order_id": 1}


class TestDatetimeUtc:
    def test_utc_now_callable(self):
        # Смоук datetime-модуля под серверный default.
        now = datetime.now()
        assert now.tzinfo is None


class TestRunForeverPropagation:
    """Ревью: исключения выходят из run_forever (БД не нужна — run_once
    подменён), чтобы reconnect-цикл продьюсера пересоздал подключение.

    Тесты СИНХРОННЫЕ: сценарий гоняется через asyncio.run() — плагин
    pytest-asyncio не требуется. CI запускает тесты common в минимальном
    окружении (pytest без async-плагина), где async-тесты падают
    «async def functions are not natively supported», а метка
    pytest.mark.asyncio даёт PytestUnknownMarkWarning.
    """

    def test_error_propagates_to_caller(self):
        relay = OutboxRelay(session_factory=None, outbox_model=None, publisher=None)

        async def broken():
            raise ConnectionError("broker dead")

        relay.run_once = broken  # type: ignore[method-assign]

        async def scenario():
            with pytest.raises(ConnectionError):
                await asyncio.wait_for(relay.run_forever(), timeout=1)

        asyncio.run(scenario())

    def test_empty_pass_keeps_looping(self):
        relay = OutboxRelay(session_factory=None, outbox_model=None, publisher=None)
        calls = []

        async def zero():
            calls.append(1)
            return 0

        relay.run_once = zero  # type: ignore[method-assign]

        async def scenario():
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(
                    relay.run_forever(interval=0.01), timeout=0.05
                )

        asyncio.run(scenario())
        assert len(calls) >= 2  # цикл живёт: пусто → спим → снова
