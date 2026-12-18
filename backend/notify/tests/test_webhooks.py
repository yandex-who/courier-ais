"""Тесты M13 (вебхуки партнёрам): планировщик, подпись, URL-политика,
клиент core-конфигурации, обработчик consumer и доставка с повторами."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest

from app.modules.webhooks import handlers
from app.modules.webhooks.partner_client import (
    CorePartnerClient,
    PartnerConfigUnavailable,
    WebhookConfig,
)
from app.modules.webhooks.planner import plan_webhook, webhook_status
from app.modules.webhooks.sender import WebhookSender, attempt_delivery
from app.modules.webhooks.signing import canonical_body, sign, verify
from app.modules.webhooks.url_policy import is_allowed
from common.enums import Initiator, OrderStatus
from common.event_models import (
    Address,
    EventEnvelope,
    OrderAssigned,
    OrderCreated,
    OrderReleased,
    OrderSnapshot,
    OrderStatusChanged,
)
from common.events import (
    ORDER_ASSIGNED,
    ORDER_CREATED,
    ORDER_RELEASED,
    ORDER_STATUS_CHANGED,
)

NOW = datetime(2026, 1, 10, 10, 0, tzinfo=timezone.utc)


def snapshot(**overrides) -> OrderSnapshot:
    data = dict(
        order_id=1050,
        status=OrderStatus.CREATED,
        source="partner",
        client_id=None,
        partner_id=5,
        external_id="SHOP-2050",
        courier_id=None,
        courier_user_id=None,
        pickup=Address(text="Лиговский пр., д. 50", lat=59.92, lon=30.36),
        dropoff=Address(text="Невский пр., д. 28", lat=59.9355, lon=30.3257),
        recipient_phone="+79111234567",
        created_at=NOW,
    )
    data.update(overrides)
    return OrderSnapshot(**data)


def payload(model) -> dict:
    return model.model_dump(mode="json")


def make_envelope(event_type: str, model) -> EventEnvelope:
    envelope = EventEnvelope.wrap(model, "core")
    return EventEnvelope(
        event_id=envelope.event_id,
        event_type=event_type,
        version=envelope.version,
        occurred_at=NOW,
        producer="core",
        payload=envelope.payload,
    )


# ---------------------------------------------------------------------
# Planner
# ---------------------------------------------------------------------

def test_created_maps_to_created_webhook():
    event = OrderCreated(order=snapshot())
    result = plan_webhook(ORDER_CREATED, payload(event), NOW.isoformat())
    assert result == (
        5,
        {
            "external_id": "SHOP-2050",
            "order_id": 1050,
            "status": "created",
            "ts": NOW.isoformat(),
        },
    )


def test_assigned_maps_to_assigned():
    event = OrderAssigned(
        order=snapshot(status=OrderStatus.ASSIGNED, courier_id=7),
        courier_id=7,
        initiator=Initiator.SYSTEM,
    )
    planned = plan_webhook(ORDER_ASSIGNED, payload(event), NOW.isoformat())
    assert planned[1]["status"] == "assigned"


def test_released_maps_back_to_created():
    event = OrderReleased(
        order=snapshot(),
        previous_courier_id=7,
        previous_courier_user_id=501,
        initiator=Initiator.COURIER,
    )
    planned = plan_webhook(ORDER_RELEASED, payload(event), NOW.isoformat())
    assert planned[1]["status"] == "created"


@pytest.mark.parametrize(
    ("new_status", "expected"),
    [
        ("picked_up", "picked_up"),
        ("in_transit", "in_transit"),
        ("delivered", "delivered"),
        ("cancelled", "cancelled"),
        ("assigned", None),
    ],
)
def test_status_changed_maps_status(new_status, expected):
    event = OrderStatusChanged(
        order=snapshot(status=OrderStatus(new_status)),
        old_status=OrderStatus.ASSIGNED,
        new_status=OrderStatus(new_status),
        initiator=Initiator.COURIER,
    )
    assert webhook_status(ORDER_STATUS_CHANGED, payload(event)) == expected
    planned = plan_webhook(ORDER_STATUS_CHANGED, payload(event), NOW.isoformat())
    if expected is None:
        assert planned is None
    else:
        assert planned[1]["status"] == expected


@pytest.mark.parametrize(
    "overrides",
    [
        {"source": "client", "partner_id": None, "external_id": None},
        {"is_test": True},
    ],
)
def test_client_and_test_orders_are_skipped(overrides):
    event = OrderCreated(order=snapshot(**overrides))
    assert plan_webhook(ORDER_CREATED, payload(event), NOW.isoformat()) is None


def test_missing_order_is_skipped():
    assert plan_webhook(ORDER_CREATED, {}, NOW.isoformat()) is None


# ---------------------------------------------------------------------
# Подпись и URL-политика
# ---------------------------------------------------------------------

def test_signature_is_stable_and_verifies_raw_body():
    body = canonical_body({"b": 2, "a": 1})
    assert body == b'{"a":1,"b":2}'
    signature = sign(body, "secret")
    assert verify(body, "secret", signature) is True
    assert verify(body, "other-secret", signature) is False
    assert verify(body + b" ", "secret", signature) is False


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://shop.example.com/webhooks/delivery", True),
        ("http://shop.example.com/webhooks/delivery", False),
        ("https://localhost/hook", False),
        ("https://127.0.0.1/hook", False),
        ("https://10.0.0.1/hook", False),
        ("https://webhook-sink:8090/hook", False),
        ("ftp://shop.example.com/hook", False),
        ("", False),
    ],
)
def test_url_policy_production(url, expected):
    assert is_allowed(url, allow_private=False) is expected


def test_url_policy_allows_private_in_dev():
    assert is_allowed("http://webhook-sink:8090/hook", allow_private=True) is True
    assert is_allowed("ftp://webhook-sink:8090/hook", allow_private=True) is False


# ---------------------------------------------------------------------
# Клиент core
# ---------------------------------------------------------------------

def run_client(response: httpx.Response | Exception) -> WebhookConfig | None:
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if isinstance(response, Exception):
            raise response
        return response

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await CorePartnerClient(client, base_url="http://core:8000").get(5)

    result = asyncio.run(run())
    assert seen and str(seen[0].url) == "http://core:8000/internal/partners/5/webhook"
    return result


def test_partner_client_parses_config():
    result = run_client(
        httpx.Response(200, json={"url": "https://shop.example.com/hook", "secret": "s3"})
    )
    assert result == WebhookConfig("https://shop.example.com/hook", "s3")


def test_partner_client_404_is_none():
    assert run_client(httpx.Response(404)) is None


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, text="boom"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json=["not", "dict"]),
        httpx.Response(200, json={"url": "https://shop.example.com/hook"}),
        httpx.Response(200, json={"url": "https://shop.example.com/hook", "secret": ""}),
        httpx.ConnectError("down", request=httpx.Request("GET", "http://core")),
    ],
)
def test_partner_client_errors_are_unavailable(response):
    with pytest.raises(PartnerConfigUnavailable):
        run_client(response)


def test_partner_client_without_url_can_have_empty_secret():
    assert run_client(httpx.Response(200, json={"url": None, "secret": ""})) == WebhookConfig(
        None, ""
    )


# ---------------------------------------------------------------------
# Handler consumer
# ---------------------------------------------------------------------

class FakeConsumer:
    def __init__(self) -> None:
        self.handlers = {}

    def on(self, event_type: str):
        def decorator(fn):
            self.handlers[event_type] = fn
            return fn

        return decorator


class FakePartners:
    def __init__(self, config: WebhookConfig | None = None, error: Exception | None = None) -> None:
        self.config = config if config is not None else WebhookConfig(
            "https://shop.example.com/hook", "secret"
        )
        self.error = error
        self.calls: list[int] = []

    async def get(self, partner_id: int):
        self.calls.append(partner_id)
        if self.error is not None:
            raise self.error
        return self.config


class FakeWebhookRepo:
    def __init__(self) -> None:
        self.enqueued: list[dict] = []

    async def enqueue(self, session, **kwargs):
        self.enqueued.append(kwargs)
        return True


def test_handler_registers_created_and_enqueues():
    consumer, repo, partners = FakeConsumer(), FakeWebhookRepo(), FakePartners()
    handlers.register(consumer, repo, partners, allow_private=False)
    assert set(consumer.handlers) == {
        ORDER_CREATED,
        ORDER_ASSIGNED,
        ORDER_RELEASED,
        ORDER_STATUS_CHANGED,
    }

    envelope = make_envelope(ORDER_CREATED, OrderCreated(order=snapshot()))
    asyncio.run(consumer.handlers[ORDER_CREATED](envelope, session=object()))

    assert len(repo.enqueued) == 1
    row = repo.enqueued[0]
    assert row["event_id"] == envelope.event_id
    assert row["partner_id"] == 5
    assert row["order_id"] == 1050
    assert row["url"] == "https://shop.example.com/hook"
    assert row["payload"]["status"] == "created"
    assert partners.calls == [5]


def test_handler_skips_partner_without_url():
    consumer, repo = FakeConsumer(), FakeWebhookRepo()
    partners = FakePartners(WebhookConfig(None, "secret"))
    handlers.register(consumer, repo, partners, allow_private=False)

    envelope = make_envelope(ORDER_CREATED, OrderCreated(order=snapshot()))
    asyncio.run(consumer.handlers[ORDER_CREATED](envelope, session=object()))
    assert repo.enqueued == []


def test_handler_skips_disallowed_url():
    consumer, repo = FakeConsumer(), FakeWebhookRepo()
    partners = FakePartners(WebhookConfig("http://webhook-sink:8090/hook", "secret"))
    handlers.register(consumer, repo, partners, allow_private=False)

    envelope = make_envelope(ORDER_CREATED, OrderCreated(order=snapshot()))
    asyncio.run(consumer.handlers[ORDER_CREATED](envelope, session=object()))
    assert repo.enqueued == []


def test_handler_propagates_partner_config_unavailable():
    consumer, repo = FakeConsumer(), FakeWebhookRepo()
    partners = FakePartners(error=PartnerConfigUnavailable("core down"))
    handlers.register(consumer, repo, partners, allow_private=False)

    envelope = make_envelope(ORDER_CREATED, OrderCreated(order=snapshot()))
    with pytest.raises(PartnerConfigUnavailable):
        asyncio.run(consumer.handlers[ORDER_CREATED](envelope, session=object()))


# ---------------------------------------------------------------------
# Sender
# ---------------------------------------------------------------------

class RecordingHTTP:
    def __init__(self, responses: list[httpx.Response | Exception] | None = None) -> None:
        self.responses = list(responses or [httpx.Response(200)])
        self.calls: list[dict] = []

    async def post(self, url, *, content, headers):
        self.calls.append({"url": url, "content": content, "headers": headers})
        response = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(response, Exception):
            raise response
        return response


def delivery_row(**overrides):
    data = dict(
        id=1,
        event_id="00000000-0000-0000-0000-000000000001",
        partner_id=5,
        order_id=1050,
        url="https://shop.example.com/hook",
        payload={"external_id": "SHOP-2050", "order_id": 1050, "status": "created", "ts": NOW.isoformat()},
        status="pending",
        attempts=0,
        next_attempt_at=NOW,
        last_error=None,
    )
    data.update(overrides)
    return SimpleNamespace(**data)


def test_attempt_delivery_sends_signed_raw_body():
    row, http = delivery_row(), RecordingHTTP()
    status = asyncio.run(
        attempt_delivery(row, http=http, secret="s3", delays=(60, 300, 1800), now=NOW)
    )
    assert status == "success"
    assert row.status == "success" and row.attempts == 1
    assert row.last_error is None and row.next_attempt_at is None

    call = http.calls[0]
    assert call["url"] == "https://shop.example.com/hook"
    assert call["headers"]["Content-Type"] == "application/json"
    assert call["headers"]["X-Delivery-Attempt"] == "1"
    assert call["headers"]["X-Event-Id"] == str(row.event_id)
    assert call["headers"]["X-Signature"] == sign(call["content"], "s3")
    assert verify(call["content"], "s3", call["headers"]["X-Signature"]) is True
    assert json.loads(call["content"]) == row.payload


def test_attempt_delivery_retries_then_fails():
    row = delivery_row()
    http = RecordingHTTP([httpx.Response(500)])
    delays = (60, 300, 1800)

    status = asyncio.run(attempt_delivery(row, http=http, secret="s3", delays=delays, now=NOW))
    assert status == "pending" and row.attempts == 1
    assert row.last_error == "HTTP 500"
    assert row.next_attempt_at == NOW + timedelta(seconds=60)

    second = NOW + timedelta(seconds=60)
    assert asyncio.run(attempt_delivery(row, http=http, secret="s3", delays=delays, now=second)) == "pending"
    assert row.attempts == 2 and row.next_attempt_at == second + timedelta(seconds=300)

    third = second + timedelta(seconds=300)
    assert asyncio.run(attempt_delivery(row, http=http, secret="s3", delays=delays, now=third)) == "pending"
    assert row.attempts == 3 and row.next_attempt_at == third + timedelta(seconds=1800)

    fourth = third + timedelta(seconds=1800)
    assert asyncio.run(attempt_delivery(row, http=http, secret="s3", delays=delays, now=fourth)) == "failed"
    assert row.attempts == 4 and row.next_attempt_at is None
    assert len(http.calls) == 4


def test_attempt_delivery_network_error_is_retryable():
    row = delivery_row()
    request = httpx.Request("POST", "https://shop.example.com/hook")
    http = RecordingHTTP([httpx.ConnectError("refused", request=request)])
    status = asyncio.run(attempt_delivery(row, http=http, secret="s3", delays=(60,), now=NOW))
    assert status == "pending"
    assert row.last_error == "ConnectError"
    assert row.next_attempt_at == NOW + timedelta(seconds=60)


def test_attempt_delivery_rejects_disallowed_url_without_http():
    row = delivery_row(url="http://127.0.0.1/hook")
    http = RecordingHTTP()
    status = asyncio.run(
        attempt_delivery(row, http=http, secret="s3", delays=(60,), now=NOW, allow_private=False)
    )
    assert status == "failed"
    assert row.last_error == "url_not_allowed"
    assert http.calls == []


class FakeSessionFactory:
    def __init__(self) -> None:
        self.commits = 0

    def __call__(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def begin(self):
        return self


class FakeWebhookSenderRepo:
    def __init__(self, rows: list) -> None:
        self.rows = rows

    async def claim_due(self, session, limit):
        return self.rows


@pytest.mark.parametrize(
    ("config", "expected_status", "expected_error"),
    [
        (None, "failed", "partner_gone"),
        (WebhookConfig("https://shop.example.com/hook", ""), "failed", "webhook secret is empty"),
    ],
)
def test_sender_handles_missing_partner_or_secret(config, expected_status, expected_error):
    row = delivery_row()
    partners = FakePartners(config if config is not None else WebhookConfig(None, ""))
    if config is None:
        async def get_none(partner_id):
            return None
        partners.get = get_none
    sender = WebhookSender(
        FakeSessionFactory(),
        FakeWebhookSenderRepo([row]),
        partners,
        RecordingHTTP(),
        delays=(60, 300, 1800),
        interval_seconds=0,
        clock=lambda: NOW,
    )
    stats = asyncio.run(sender.run_once())
    assert stats == {expected_status: 1}
    assert row.status == expected_status
    assert row.last_error == expected_error


def test_sender_delivers_claim_due_row():
    row = delivery_row()
    partners = FakePartners()
    http = RecordingHTTP()
    sender = WebhookSender(
        FakeSessionFactory(),
        FakeWebhookSenderRepo([row]),
        partners,
        http,
        delays=(60, 300, 1800),
        interval_seconds=0,
        clock=lambda: NOW,
    )
    stats = asyncio.run(sender.run_once())
    assert stats == {"success": 1}
    assert len(http.calls) == 1
    assert partners.calls == [5]
