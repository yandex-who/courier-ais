"""Тесты порядка остановок в маршруте (nearest_neighbor_route)."""
from __future__ import annotations

from app.modules.routing.ordering import nearest_neighbor_route
from app.modules.routing.schemas import RoutePoint


def make_point(
    order_id: int,
    stop_type: str,
    lat: float,
    lon: float,
    seq: int = 1,
) -> RoutePoint:
    return RoutePoint(
        order_id=order_id,
        stop_type=stop_type,
        address_text="тестовый адрес",
        lat=lat,
        lon=lon,
        seq=seq,
    )


class TestNearestNeighborRoute:
    def test_empty(self):
        ordered, total_km = nearest_neighbor_route(59.93, 30.33, [])
        assert ordered == []
        assert total_km == 0.0

    def test_only_dropoff_is_allowed(self):
        """Курьер уже забрал заказ: во входе остался только dropoff."""
        dropoff = make_point(1, "dropoff", 59.9358, 30.3259)

        ordered, total_km = nearest_neighbor_route(59.93, 30.33, [dropoff])

        assert ordered == [dropoff]
        assert ordered[0].seq == 1
        assert total_km > 0

    def test_only_dropoffs_ordered_by_distance(self):
        """Без pickup доступны все dropoff, порядок — по ближайшему."""
        near = make_point(1, "dropoff", 59.9310, 30.3310)
        far = make_point(2, "dropoff", 59.9900, 30.4000)

        ordered, _ = nearest_neighbor_route(59.93, 30.33, [far, near])

        assert ordered == [near, far]

    def test_pickup_before_its_dropoff(self):
        """Dropoff заказа недоступен, пока не выполнен его pickup."""
        dropoff = make_point(1, "dropoff", 59.9310, 30.3310)
        pickup = make_point(1, "pickup", 59.9900, 30.4000)

        ordered, _ = nearest_neighbor_route(59.93, 30.33, [dropoff, pickup])

        assert ordered == [pickup, dropoff]
        assert [point.seq for point in ordered] == [1, 2]

    def test_dropoff_without_pickup_available_while_other_pickup_pending(self):
        """Заказ уже забран: его dropoff доступен, хотя у другого заказа ещё pickup."""
        pickup = make_point(1, "pickup", 59.9900, 30.4000)
        dropoff = make_point(2, "dropoff", 59.9310, 30.3310)

        ordered, _ = nearest_neighbor_route(59.93, 30.33, [pickup, dropoff])

        # dropoff ближе и его pickup отсутствует во входе → едем сначала на него
        assert ordered == [dropoff, pickup]

    def test_multiple_orders_pickup_then_dropoff(self):
        """Для каждого заказа pickup идёт раньше своего dropoff."""
        pickup_1 = make_point(1, "pickup", 59.9310, 30.3310)
        dropoff_1 = make_point(1, "dropoff", 59.9400, 30.3400)
        pickup_2 = make_point(2, "pickup", 59.9350, 30.3350)
        dropoff_2 = make_point(2, "dropoff", 59.9450, 30.3450)

        ordered, _ = nearest_neighbor_route(
            59.93,
            30.33,
            [dropoff_1, pickup_2, dropoff_2, pickup_1],
        )

        positions = {id(point): index for index, point in enumerate(ordered)}
        for order_id, pickup, dropoff in (
            (1, pickup_1, dropoff_1),
            (2, pickup_2, dropoff_2),
        ):
            assert positions[id(pickup)] < positions[id(dropoff)], (
                f"pickup заказа {order_id} должен быть раньше dropoff"
            )

    def test_seq_is_renumbered(self):
        first = make_point(1, "dropoff", 59.9310, 30.3310, seq=9)
        second = make_point(2, "dropoff", 59.9900, 30.4000, seq=42)

        ordered, _ = nearest_neighbor_route(59.93, 30.33, [second, first])

        assert [point.seq for point in ordered] == [1, 2]
