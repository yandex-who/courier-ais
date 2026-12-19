"""Юнит-тесты чистого правила смен (задача 9 плана).

resolve_shift_status — чистая функция без БД/сети: free/busy считаются
от счётчика активных заказов против лимита, off — «запертый» статус,
который пересчёт не трогает. Кривые входы (отрицательный счёт, лимит ≤ 0)
— ошибка программирования: падаем громко, а не тиражируем мусор.
"""
from __future__ import annotations

import pytest

from common.enums import ShiftStatus

from app.modules.couriers.shift_rules import resolve_shift_status, shift_changed_event


class TestResolveShiftStatus:
    def test_off_is_locked(self):
        """off проходит пересчёт насквозь: вышедший со смены не «занятее»
        от назначения (прямое назначение админом не открывает смену)."""
        assert resolve_shift_status(ShiftStatus.OFF, 0, 10) == ShiftStatus.OFF
        assert resolve_shift_status(ShiftStatus.OFF, 7, 10) == ShiftStatus.OFF
        assert resolve_shift_status(ShiftStatus.OFF, 10, 10) == ShiftStatus.OFF

    def test_free_below_limit(self):
        assert resolve_shift_status(ShiftStatus.FREE, 0, 10) == ShiftStatus.FREE
        assert resolve_shift_status(ShiftStatus.FREE, 9, 10) == ShiftStatus.FREE
        # busy с освободившимся слотом → free (счётчик упал)
        assert resolve_shift_status(ShiftStatus.BUSY, 9, 10) == ShiftStatus.FREE

    def test_busy_at_limit(self):
        """«Занят» = активных не меньше лимита (>=, не >): заполненный
        лимит уже не оставляет слота под следующее назначение."""
        assert resolve_shift_status(ShiftStatus.FREE, 10, 10) == ShiftStatus.BUSY
        assert resolve_shift_status(ShiftStatus.BUSY, 10, 10) == ShiftStatus.BUSY
        assert resolve_shift_status(ShiftStatus.FREE, 12, 10) == ShiftStatus.BUSY

    def test_limit_one(self):
        """Крайний случай лимита 1: ноль заказов — свободен, один — занят."""
        assert resolve_shift_status(ShiftStatus.FREE, 0, 1) == ShiftStatus.FREE
        assert resolve_shift_status(ShiftStatus.FREE, 1, 1) == ShiftStatus.BUSY

    def test_negative_count_raises(self):
        with pytest.raises(ValueError):
            resolve_shift_status(ShiftStatus.FREE, -1, 10)

    def test_non_positive_limit_raises(self):
        with pytest.raises(ValueError):
            resolve_shift_status(ShiftStatus.FREE, 0, 0)
        with pytest.raises(ValueError):
            resolve_shift_status(ShiftStatus.FREE, 0, -3)


class TestShiftChangedEvent:
    def test_payload_matches_contract(self):
        """payload события — ровно поля CourierShiftChanged из common."""
        payload = shift_changed_event(7, ShiftStatus.BUSY, "лимит заполнен")
        assert payload == {
            "courier_id": 7,
            "shift_status": ShiftStatus.BUSY,
            "reason": "лимит заполнен",
        }
