"""Чистые правила смен курьера (М2, задача 9 плана работ) — без БД и сети.

Статус «Свободен/Занят» — вычислимый, а не кликабельный: он пересчитывается
по числу активных заказов курьера (assigned/picked_up/in_transit) против
его лимита max_active_orders. «Не на смене» (off) — единственный статус,
который ставится только руками, через shift/end.

ending («заканчивает смену», репорт Макара) — второй ручной статус: его
ставит shift/end, пока у курьера есть активные заказы (прежний ответ 409
active_orders_exist не давал курьеру с непрерывным потоком заказов ни
закрыть смену, ни перестать получать новые). ending — «запертый»
направленный статус: новые заказы курьеру не назначаются (кандидаты
автоназначения — только free/busy), активные он доезжает, и когда
последний активный заказ закрыт (доставлен / отменён / отказ / снятие),
пересчёт САМ переводит курьера в off. До этого момента ending пересчётом
не меняется — свободных слотов у «заканчивающего» не бывает.

Единая точка правила нужна потому, что shift_status меняют ДВА модуля:
- couriers — shift/start (→ free/busy по лимиту) и shift/end (→ off/ending);
- orders — assign / release / статусы / отмена меняют счётчик активных
  заказов, и free↔busy пересчитывается той же транзакцией, а ending при
  обнулении счётчика переходит в off (модуль orders — единственный, кто
  меняет заказ, см. README core; правило — его же; копия пересчёта у
  партнёра — см. partners/service._recalc_courier_shift).

Событие courier.shift_changed публикуется при каждом РЕАЛЬНОМ изменении
(в т.ч. free→busy и ending→off), поэтому подписчик dispatch
(consumers.on_shift_changed) обходит очередь и после того, как курьер
освободился.
"""
from __future__ import annotations

from common.enums import ShiftStatus


def resolve_shift_status(
    current: ShiftStatus,
    active_orders: int,
    max_active_orders: int,
) -> ShiftStatus:
    """Пересчитать смену курьера после мутации заказа.

    Правило (задача 9 + репорт Макара):
    - на смене (free) курьер «Занят», когда лимит исчерпан, и «Свободен»,
      пока есть слот — free/busy считаются от счётчика;
    - off — «запертый» статус: пересчёт его не трогает (вышедший со смены
      не должен «занятеть» от назначения; прямое назначение админом
      заказа off-курьеру — допустимо, и смена от этого не открывается);
    - ending — направленный «запертый» статус: активных заказов больше
      нет → off (смена закрыта, событие об этом расскажет), ещё есть →
      остаётся ending (курьер доезжает последнее; free/busy ему не
      пересчитываются — новых заказов он не получает в принципе).

    Отрицательный счёт или лимит ≤ 0 — ошибка программирования: считаем,
    что БД не врёт, и падаем громко, а не тиражируем мусорный статус.
    """
    if active_orders < 0:
        raise ValueError("active_orders cannot be negative")
    if max_active_orders <= 0:
        raise ValueError("max_active_orders must be positive")

    if current == ShiftStatus.OFF:
        return ShiftStatus.OFF
    if current == ShiftStatus.ENDING:
        return ShiftStatus.OFF if active_orders == 0 else ShiftStatus.ENDING
    return (
        ShiftStatus.BUSY if active_orders >= max_active_orders else ShiftStatus.FREE
    )


def shift_changed_event(
    courier_id: int, new_status: ShiftStatus, reason: str | None = None
) -> dict:
    """payload события courier.shift_changed (контракт CourierShiftChanged).

    Хелпер держит форму события рядом с правилом, чтобы поля не разъехались
    при правках: courier_id — couriers.id, shift_status — ShiftStatus
    (включая ending), reason — человекочитаемая причина пересчёта (для
    журналов; в контракт поле уже входит и к потребителю попадает как есть).
    """
    return {
        "courier_id": courier_id,
        "shift_status": new_status,
        "reason": reason,
    }
