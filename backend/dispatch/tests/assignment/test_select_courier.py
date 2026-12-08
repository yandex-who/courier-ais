"""
Тесты функции select_courier: все ветки (is_test, auto_assign_disabled, фильтры, выбор ближайшего, тай-брейк).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from app.modules.assignment.schemas import CourierCandidate
from app.modules.assignment.service import select_courier

# Сентинел для отличия "не передан" от "передан None"
_UNSET = object()


class TestSelectCourier:
    """Тесты функции select_courier."""

    @staticmethod
    def make_candidate(
        courier_id: int,
        lat: float,
        lon: float,
        active_orders: int = 0,
        max_active_orders: int = 3,
        is_on_shift: bool = True,
        last_position_at: Any = _UNSET,
    ) -> CourierCandidate:
        # _UNSET означает "не передан" — ставим now
        # None передан явно — оставляем None
        if last_position_at is _UNSET:
            last_position_at = datetime.now(timezone.utc)
        return CourierCandidate(
            courier_id=courier_id,
            lat=lat,
            lon=lon,
            active_orders=active_orders,
            max_active_orders=max_active_orders,
            is_on_shift=is_on_shift,
            last_position_at=last_position_at,
        )

    @staticmethod
    def make_now() -> datetime:
        return datetime.now(timezone.utc)

    # --- Блокирующие условия (НЭ8, НЭ7) ---

    def test_is_test_returns_none(self):
        """Тестовый заказ (НЭ8) → никогда не назначается."""
        candidates = [self.make_candidate(1, 59.93, 30.33)]
        courier_id, dist, degraded = select_courier(
            candidates=candidates,
            pickup_lat=59.93,
            pickup_lon=30.33,
            is_test=True,
            auto_assign_disabled=False,
            now=self.make_now(),
        )
        assert courier_id is None
        assert dist is None
        assert degraded is False

    def test_auto_assign_disabled_returns_none(self):
        """Автоназначение отключено админом (НЭ7) → не назначается."""
        candidates = [self.make_candidate(1, 59.93, 30.33)]
        courier_id, dist, degraded = select_courier(
            candidates=candidates,
            pickup_lat=59.93,
            pickup_lon=30.33,
            is_test=False,
            auto_assign_disabled=True,
            now=self.make_now(),
        )
        assert courier_id is None
        assert dist is None
        assert degraded is False

    # --- Фильтры внутри select_courier ---

    def test_filters_off_shift(self):
        """Курьер не на смене (is_on_shift=False) → пропускается."""
        candidates = [
            self.make_candidate(1, 59.93, 30.33, is_on_shift=False),
            self.make_candidate(2, 59.93, 30.33, is_on_shift=True),
        ]
        courier_id, dist, degraded = select_courier(
            candidates=candidates,
            pickup_lat=59.93,
            pickup_lon=30.33,
            is_test=False,
            auto_assign_disabled=False,
            now=self.make_now(),
        )
        assert courier_id == 2
        assert degraded is False

    def test_filters_active_orders_limit(self):
        """active_orders >= max_active_orders → пропускается."""
        candidates = [
            self.make_candidate(1, 59.93, 30.33, active_orders=3, max_active_orders=3),
            self.make_candidate(2, 59.93, 30.33, active_orders=1, max_active_orders=3),
        ]
        courier_id, dist, degraded = select_courier(
            candidates=candidates,
            pickup_lat=59.93,
            pickup_lon=30.33,
            is_test=False,
            auto_assign_disabled=False,
            now=self.make_now(),
        )
        assert courier_id == 2
        assert degraded is False

    def test_filters_no_position(self):
        """last_position_at=None → пропускается."""
        candidates = [
            self.make_candidate(1, 59.93, 30.33, last_position_at=None),
            self.make_candidate(2, 59.93, 30.33),
        ]
        courier_id, dist, degraded = select_courier(
            candidates=candidates,
            pickup_lat=59.93,
            pickup_lon=30.33,
            is_test=False,
            auto_assign_disabled=False,
            now=self.make_now(),
        )
        assert courier_id == 2
        assert degraded is False

    def test_filters_stale_position(self):
        """Координаты старше max_coord_age_minutes → пропускается."""
        now = self.make_now()
        stale = now - timedelta(minutes=10)
        fresh = now - timedelta(minutes=1)

        candidates = [
            self.make_candidate(1, 59.93, 30.33, last_position_at=stale),
            self.make_candidate(2, 59.93, 30.33, last_position_at=fresh),
        ]
        courier_id, dist, degraded = select_courier(
            candidates=candidates,
            pickup_lat=59.93,
            pickup_lon=30.33,
            is_test=False,
            auto_assign_disabled=False,
            now=now,
            max_coord_age_minutes=5,
        )
        assert courier_id == 2
        assert degraded is False

    def test_filters_future_position_beyond_skew(self):
        """Позиция из будущего дальше допуска рассинхрона часов → пропускается."""
        now = self.make_now()
        future = now + timedelta(seconds=61)

        candidates = [
            self.make_candidate(1, 59.93, 30.33, last_position_at=future),
            self.make_candidate(2, 59.93, 30.33, last_position_at=now),
        ]
        courier_id, dist, degraded = select_courier(
            candidates=candidates,
            pickup_lat=59.93,
            pickup_lon=30.33,
            is_test=False,
            auto_assign_disabled=False,
            now=now,
        )
        assert courier_id == 2
        assert degraded is False

    def test_accepts_slightly_future_position(self):
        """Небольшой рассинхрон часов (+10 с) не мешает назначению."""
        now = self.make_now()
        slightly_future = now + timedelta(seconds=10)

        candidates = [
            self.make_candidate(1, 59.93, 30.33, last_position_at=slightly_future),
        ]
        courier_id, dist, degraded = select_courier(
            candidates=candidates,
            pickup_lat=59.93,
            pickup_lon=30.33,
            is_test=False,
            auto_assign_disabled=False,
            now=now,
        )
        assert courier_id == 1
        assert dist == 0.0
        assert degraded is False

    def test_accepts_position_at_skew_boundary(self):
        """Ровно +60 с — ещё в пределах допуска."""
        now = self.make_now()
        future = now + timedelta(seconds=60)

        candidates = [
            self.make_candidate(1, 59.93, 30.33, last_position_at=future),
        ]
        courier_id, dist, degraded = select_courier(
            candidates=candidates,
            pickup_lat=59.93,
            pickup_lon=30.33,
            is_test=False,
            auto_assign_disabled=False,
            now=now,
        )
        assert courier_id == 1
        assert degraded is False

    def test_all_filtered_out_returns_none_not_degraded(self):
        """Все кандидаты отфильтрованы → None, degraded=False (не ошибка, просто нет свободных)."""
        candidates = [
            self.make_candidate(1, 59.93, 30.33, is_on_shift=False),
            self.make_candidate(2, 59.93, 30.33, active_orders=3, max_active_orders=3),
        ]
        courier_id, dist, degraded = select_courier(
            candidates=candidates,
            pickup_lat=59.93,
            pickup_lon=30.33,
            is_test=False,
            auto_assign_disabled=False,
            now=self.make_now(),
        )
        assert courier_id is None
        assert dist is None
        assert degraded is False

    # --- Выбор ближайшего ---

    def test_picks_nearest(self):
        """Выбирает курьера с минимальным расстоянием."""
        candidates = [
            self.make_candidate(1, 59.93, 30.33),  # ~0 км
            self.make_candidate(2, 59.95, 30.35),  # ~2.2 км
            self.make_candidate(3, 60.00, 30.50),  # ~8 км
        ]
        courier_id, dist, degraded = select_courier(
            candidates=candidates,
            pickup_lat=59.93,
            pickup_lon=30.33,
            is_test=False,
            auto_assign_disabled=False,
            now=self.make_now(),
        )
        assert courier_id == 1
        assert dist == 0.0
        assert degraded is False

    def test_picks_nearest_not_first_in_list(self):
        """Ближайший не первый в списке — всё равно выбирается."""
        candidates = [
            self.make_candidate(1, 59.95, 30.35),  # дальше
            self.make_candidate(2, 59.93, 30.33),  # ближе
        ]
        courier_id, dist, degraded = select_courier(
            candidates=candidates,
            pickup_lat=59.93,
            pickup_lon=30.33,
            is_test=False,
            auto_assign_disabled=False,
            now=self.make_now(),
        )
        assert courier_id == 2
        assert dist == 0.0

    # --- Тай-брейк по активным заказам ---

    def test_tie_break_by_active_orders(self):
        """При равном расстоянии — выбирает с меньшим active_orders."""
        candidates = [
            self.make_candidate(1, 59.93, 30.33, active_orders=2),
            self.make_candidate(2, 59.93, 30.33, active_orders=0),
        ]
        courier_id, dist, degraded = select_courier(
            candidates=candidates,
            pickup_lat=59.93,
            pickup_lon=30.33,
            is_test=False,
            auto_assign_disabled=False,
            now=self.make_now(),
        )
        assert courier_id == 2
        assert dist == 0.0
        assert degraded is False

    def test_tie_break_distance_priority(self):
        """Расстояние важнее active_orders: ближе с 2 заказами > дальше с 0."""
        candidates = [
            self.make_candidate(1, 59.93, 30.33, active_orders=2),
            self.make_candidate(2, 59.94, 30.34, active_orders=0),
        ]
        courier_id, dist, degraded = select_courier(
            candidates=candidates,
            pickup_lat=59.93,
            pickup_lon=30.33,
            is_test=False,
            auto_assign_disabled=False,
            now=self.make_now(),
        )
        assert courier_id == 1
        assert dist == 0.0

    # --- Валидация входных параметров ---

    def test_requires_timezone_aware_now(self):
        """now должен быть timezone-aware."""
        candidates = [self.make_candidate(1, 59.93, 30.33)]
        naive_now = datetime.now()  # без tzinfo
        with pytest.raises(ValueError, match="now must be timezone-aware"):
            select_courier(
                candidates=candidates,
                pickup_lat=59.93,
                pickup_lon=30.33,
                is_test=False,
                auto_assign_disabled=False,
                now=naive_now,
            )

    def test_rejects_negative_max_age(self):
        """max_coord_age_minutes не может быть отрицательным."""
        candidates = [self.make_candidate(1, 59.93, 30.33)]
        with pytest.raises(ValueError, match="max_coord_age_minutes cannot be negative"):
            select_courier(
                candidates=candidates,
                pickup_lat=59.93,
                pickup_lon=30.33,
                is_test=False,
                auto_assign_disabled=False,
                now=self.make_now(),
                max_coord_age_minutes=-1,
            )

    # --- Чистота функции ---

    def test_pure_function_same_input_same_output(self):
        """Чистая функция: один вход → один выход."""
        # Фиксированный now для детерминированности
        fixed_now = datetime(2026, 12, 7, 12, 0, 0, tzinfo=timezone.utc)
        fixed_pos = datetime(2026, 12, 7, 11, 59, 0, tzinfo=timezone.utc)

        candidates = [
            CourierCandidate(
                courier_id=1, lat=59.93, lon=30.33, active_orders=0, max_active_orders=3,
                is_on_shift=True, last_position_at=fixed_pos,
            ),
            CourierCandidate(
                courier_id=2, lat=59.94, lon=30.34, active_orders=0, max_active_orders=3,
                is_on_shift=True, last_position_at=fixed_pos,
            ),
        ]
        r1 = select_courier(candidates, 59.93, 30.33, False, False, fixed_now)
        r2 = select_courier(candidates, 59.93, 30.33, False, False, fixed_now)
        assert r1 == r2 == (1, 0.0, False)

    def test_does_not_mutate_input(self):
        """Не мутирует входной список."""
        candidates = [self.make_candidate(1, 59.93, 30.33)]
        original_len = len(candidates)
        select_courier(candidates, 59.93, 30.33, False, False, self.make_now())
        assert len(candidates) == original_len


class TestSelectCourierEdgeCases:
    """Граничные случаи."""

    def test_single_candidate(self):
        candidates = [CourierCandidate(
            courier_id=42,
            lat=59.93,
            lon=30.33,
            active_orders=0,
            max_active_orders=3,
            is_on_shift=True,
            last_position_at=datetime.now(timezone.utc),
        )]
        courier_id, dist, degraded = select_courier(
            candidates, 59.93, 30.33, False, False, datetime.now(timezone.utc)
        )
        assert courier_id == 42
        assert dist == 0.0
        assert degraded is False

    def test_distance_rounded(self):
        """Расстояние округляется до 2 знаков."""
        candidates = [CourierCandidate(
            courier_id=1,
            lat=59.94,
            lon=30.34,
            active_orders=0,
            max_active_orders=3,
            is_on_shift=True,
            last_position_at=datetime.now(timezone.utc),
        )]
        courier_id, dist, degraded = select_courier(
            candidates, 59.93, 30.33, False, False, datetime.now(timezone.utc)
        )
        assert dist is not None
        assert round(dist, 2) == dist

    def test_custom_max_coord_age(self):
        """Работает с кастомным max_coord_age_minutes."""
        now = datetime.now(timezone.utc)
        pos_3min = now - timedelta(minutes=3)
        pos_7min = now - timedelta(minutes=7)

        candidates = [
            CourierCandidate(courier_id=1, lat=59.93, lon=30.33, active_orders=0, max_active_orders=3,
                           is_on_shift=True, last_position_at=pos_3min),
            CourierCandidate(courier_id=2, lat=59.93, lon=30.33, active_orders=0, max_active_orders=3,
                           is_on_shift=True, last_position_at=pos_7min),
        ]
        # max_age=5 -> pos_7min отфильтруется
        courier_id, dist, degraded = select_courier(
            candidates, 59.93, 30.33, False, False, now, max_coord_age_minutes=5
        )
        assert courier_id == 1
        assert degraded is False