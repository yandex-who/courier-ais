from __future__ import annotations

import logging

from common.enums import OrderStatus, ShiftStatus
from common.events import (
    COURIER_SHIFT_CHANGED,
    ORDER_ASSIGNED,
    ORDER_CREATED,
    ORDER_RELEASED,
    ORDER_STATUS_CHANGED,
)
from common.messaging import BaseConsumer

log = logging.getLogger(__name__)

FREED = {OrderStatus.DELIVERED, OrderStatus.CANCELLED}


def build_consumer(connection, session_factory, processed_event_model, *, workflow, sweeper, recalc) -> BaseConsumer:
    consumer = BaseConsumer(connection, "dispatch.main", session_factory, processed_event_model)

    @consumer.on(ORDER_CREATED)
    async def on_created(env, session) -> None:
        order = env.parse().order
        outcome = await workflow.try_assign(order)
        log.info("order.created order=%s -> %s", order.order_id, outcome.value)

    @consumer.on(ORDER_RELEASED)
    async def on_released(env, session) -> None:
        event = env.parse()
        # отказавшемуся курьеру этот заказ не предлагаем (иначе он снова самый близкий)
        workflow.remember_refusal(event.order.order_id, event.previous_courier_id)
        outcome = await workflow.try_assign(event.order, exclude=[event.previous_courier_id])
        recalc.request(event.previous_courier_id)
        log.info("order.released order=%s -> %s", event.order.order_id, outcome.value)

    @consumer.on(ORDER_ASSIGNED)
    async def on_assigned(env, session) -> None:
        recalc.request(env.parse().courier_id)

    @consumer.on(ORDER_STATUS_CHANGED)
    async def on_status_changed(env, session) -> None:
        event = env.parse()
        if event.order.courier_id:
            recalc.request(event.order.courier_id)
        if event.new_status in FREED:
            sweeper.request("курьер освободился")

    @consumer.on(COURIER_SHIFT_CHANGED)
    async def on_shift_changed(env, session) -> None:
        event = env.parse()
        if event.shift_status != ShiftStatus.OFF:
            sweeper.request("курьер вышел на смену")

    return consumer
