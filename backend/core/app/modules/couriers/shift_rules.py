"""Чистые правила смен курьера (М2, задача 9 плана работ) — без БД и сети.

Статус «Свободен/Занят» — вычислимый, а не кликабельный: он пересчитывается
по числу активных заказов курьера (assigned/picked_up/in_transit) против
его лимита max_active_orders. «Не на смене» (off) — единственный статус,
который ставится только руками, через shift/end.

Единая точка правила нужна потому, что shift_status меняют ДВА модуля:
- couriers — shift/start (→ free) и shift/end (→ off);
- orders — assign / release / статусы / отмена меняют счётчик активных
  заказов, и free↔busy пересчитывается той же транзакцией (модуль orders —
  единственный, кто меняет заказ, см. README core; правило — его же).

Событие courier.shift_changed публикуется при каждом РЕАЛЬНОМ изменении
(в т.ч. free→busy), поэтому подписчик dispatch (consumers.on_shift_changed)
обходит очередь и после того, как курьер освободился.
"""
from __future__ import annotations

from common.enums import ShiftStatus


def resolve_shift_status(
    current: ShiftStatus,
    active_orders: int,
    max_active_orders: int,
) -> ShiftStatus:
    """Пересчитать free/busy по лимиту. off — «запертый» статус.

    Правило (задача 9): на смене курьер «Свободен», пока активных заказов
    меньше лимита, и «Занят», когда лимит исчерпан. «Не на смене» меняется
    только shift/end — здесь off проходит насквозь без пересчёта: вышедший
    со смены не должен «занятеть» от назначения (прямое назначение админом
    заказа off-курьеру — допустимо, и смена от этого не открывается).

    Отрицательный счёт или лимит ≤ 0 — ошибка программирования: считаем,
    что БД не врёт, и падаем громко, а не тиражируем мусорный статус.
    """
    if active_orders < 0:
        raise ValueError("active_orders cannot be negative")
    if max_active_orders <= 0:
        raise ValueError("max_active_orders must be positive")

    if current == ShiftStatus.OFF:
        return ShiftStatus.OFF
    return (
        ShiftStatus.BUSY if active_orders >= max_active_orders else ShiftStatus.FREE
    )


def shift_changed_event(
    courier_id: int, new_status: ShiftStatus, reason: str | None = None
) -> dict:
    """payload события courier.shift_changed (контракт CourierShiftChanged).

    Хелпер держит форму события рядом с правилом, чтобы поля не разъехались
    при правках: courier_id — couriers.id, shift_status — ShiftStatus,
    reason — человекочитаемая причина пересчёта (для журналов; в контракт
    поле уже входит и к потребителю попадает как есть).
    """
    return {
        "courier_id": courier_id,
        "shift_status": new_status,
        "reason": reason,
    }
