from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assignment.schemas import CourierCandidate


async def get_available_couriers(
    session: AsyncSession,
) -> list[CourierCandidate]:
    """
    Получает данные курьеров, необходимые для выбора исполнителя.

    В дальнейшем:
    - данные о курьерах, сменах и активных заказах
      будут получаться из Core;
    - последние координаты — из Tracking.

    Пока возвращает пустой список, поскольку интеграция
    с Core и Tracking ещё не реализована.
    """

    # TODO:
    # 1. Получить курьеров и их состояние из Core.
    # 2. Получить последние координаты из Tracking.
    # 3. Сформировать список CourierCandidate.

    return []


async def get_courier_by_id(
    session: AsyncSession,
    courier_id: int,
) -> CourierCandidate | None:
    """
    Получает информацию об одном курьере.

    Может использоваться при дополнительной проверке
    курьера перед назначением заказа.
    """

    # TODO:
    # Получить информацию о курьере из Core
    # и его последние координаты из Tracking.

    return None
