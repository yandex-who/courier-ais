EXCHANGE = "delivery.events"
DLX = "delivery.events.dlx"

ORDER_CREATED = "order.created"
ORDER_ASSIGNED = "order.assigned"
ORDER_RELEASED = "order.released"
ORDER_STATUS_CHANGED = "order.status_changed"
ORDER_ETA_CHANGED = "order.eta_changed"
COURIER_SHIFT_CHANGED = "courier.shift_changed"

QUEUES: dict[str, list[str]] = {
    "dispatch.main": ["order.*", "courier.*"],
    "notify.push_email": ["order.*"],
    "notify.webhooks": ["order.*"],
}
