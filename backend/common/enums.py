from enum import StrEnum


class Role(StrEnum):
    CLIENT = "client"      # Клиент
    COURIER = "courier"    # Курьер
    ADMIN = "admin"        # Администратор


class OrderStatus(StrEnum):
    CREATED = "created"        # Создан
    ASSIGNED = "assigned"      # Назначен
    PICKED_UP = "picked_up"    # Забран
    IN_TRANSIT = "in_transit"  # В пути
    DELIVERED = "delivered"    # Доставлен
    CANCELLED = "cancelled"    # Отменён


class ShiftStatus(StrEnum):
    FREE = "free"      # Свободен
    BUSY = "busy"      # Занят
    ENDING = "ending"  # Заканчивает смену (активные заказы доезжает, новых не получает)
    OFF = "off"        # Не на смене


class VehicleType(StrEnum):
    FOOT = "foot"        # Пешком
    BIKE = "bike"        # Велосипед
    SCOOTER = "scooter"  # Самокат
    CAR = "car"          # Автомобиль


class Initiator(StrEnum):
    CLIENT = "client"
    COURIER = "courier"
    ADMIN = "admin"
    PARTNER = "partner"
    SYSTEM = "system"


class StopType(StrEnum):
    PICKUP = "pickup"    # Забор
    DROPOFF = "dropoff"  # Доставка


class NotificationType(StrEnum):
    ORDER_CREATED = "order_created"        # Заказ создан
    COURIER_ASSIGNED = "courier_assigned"  # Назначен курьер
    COURIER_ON_THE_WAY = "courier_on_the_way"  # Курьер в пути
    DELIVERED = "delivered"                # Доставлено
    CANCELLED = "cancelled"                # Отмена
    ORDER_REMOVED = "order_removed"  # заказ снят с курьера (переназначение админом)
    ETA_CHANGED = "eta_changed"  # ожидаемое время доставки изменилось больше чем на 10 минут


class NotificationChannel(StrEnum):
    PUSH = "push"
    EMAIL = "email"
    WEBHOOK = "webhook"
