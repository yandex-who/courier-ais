"""
Слой данных модуля partners: доступ к схеме БД `core` (и только к ней).

Хранит ключи (api_key — sha256-hex, миграция 0003), ищет партнёра по
хэшу ключа (аутентификация X-API-Key) и читает заказы партнёра.
Мутации заказа (создание/отмена) идут через сервисный слой — он зовёт
OrderService для событий и журналов; репозиторий не дублирует логику
переходов, а даёт только точечные чтения для идемпотентности.

Идемпотентность (задача 14): уникальный индекс uq_orders_partner_external
(partner_id, external_id); проверка «существует ли external_id» — до INSERT,
гонка двух параллельных созданий добивается IntegrityError.
"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Order, Partner
from app.modules.partners.security import hash_api_key
from common.enums import OrderStatus


class PartnerRepository:
    """Чтение/запись core.partners + точечные чтения заказов партнёра."""

    def __init__(self, session: AsyncSession):
        self.session = session

    # ------------------------------------------------------------------
    # Партнёры
    # ------------------------------------------------------------------

    def add(self, partner: Partner) -> None:
        """Поставить партнёра в сессию (INSERT при flush/commit)."""
        self.session.add(partner)

    async def get_by_id(self, partner_id: int) -> Partner | None:
        """Партнёр по PK или None."""
        return await self.session.get(Partner, partner_id)

    async def get_by_id_for_update(self, partner_id: int) -> Partner | None:
        """Партнёр по PK с блокировкой строки (SELECT ... FOR UPDATE).

        Для перевыпуска ключа (задача 15: «reissue атомарно»): два
        параллельных перевыпуска не выдают два разных живых ключа.
        """
        res = await self.session.execute(
            select(Partner).where(Partner.id == partner_id).with_for_update()
        )
        return res.scalar_one_or_none()

    async def get_by_api_key(self, raw_key: str) -> Partner | None:
        """Партнёр по X-API-Key: сравнение хэшей, не открытых текстов.

        Неверный ключ неотличим от «нет такого» — один SELECT по
        уникальному индексу uq_partners_api_key (sha256-hex).
        """
        res = await self.session.execute(
            select(Partner).where(Partner.api_key == hash_api_key(raw_key))
        )
        return res.scalar_one_or_none()

    async def name_exists(self, name: str) -> bool:
        """Занято ли имя партнёра (регистрация: имена уникальны по смыслу)."""
        res = await self.session.execute(
            select(func.count()).select_from(Partner).where(Partner.name == name)
        )
        return bool(res.scalar_one())

    # ------------------------------------------------------------------
    # Заказы партнёра (точечные чтения для идемпотентности и статусов)
    # ------------------------------------------------------------------

    async def get_order_by_external_id(
        self, partner_id: int, external_id: str
    ) -> Order | None:
        """Заказ по (partner_id, external_id) — идемпотентность создания.

        Тот же ключ, что у уникального индекса uq_orders_partner_external:
        повторный POST с тем же external_id находит существующий заказ.
        """
        res = await self.session.execute(
            select(Order)
            .where(Order.partner_id == partner_id)
            .where(Order.external_id == external_id)
        )
        return res.scalar_one_or_none()

    async def get_order_by_id(self, partner_id: int, order_id: int) -> Order | None:
        """Заказ партнёра по PK (без блокировки — чтение статуса/карточки)."""
        res = await self.session.execute(
            select(Order)
            .where(Order.id == order_id)
            .where(Order.partner_id == partner_id)
        )
        return res.scalar_one_or_none()

    async def get_order_for_update(
        self, partner_id: int, order_id: int
    ) -> Order | None:
        """Заказ партнёра по PK с блокировкой строки (отмена: как assign)."""
        res = await self.session.execute(
            select(Order)
            .where(Order.id == order_id)
            .where(Order.partner_id == partner_id)
            .with_for_update()
        )
        return res.scalar_one_or_none()

    async def list_orders(
        self,
        partner_id: int,
        *,
        statuses: list[OrderStatus] | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Order], int]:
        """Заказы партнёра (только свои — фильтр по partner_id), новые сверху.

        statuses — фильтр «активные/история» (как list_by_client в orders).
        """
        stmt = select(Order).where(Order.partner_id == partner_id)
        count_stmt = (
            select(func.count())
            .select_from(Order)
            .where(Order.partner_id == partner_id)
        )
        if statuses is not None:
            stmt = stmt.where(Order.status.in_(statuses))
            count_stmt = count_stmt.where(Order.status.in_(statuses))
        res = await self.session.execute(
            stmt.order_by(Order.created_at.desc(), Order.id.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        total = await self.session.execute(count_stmt)
        return list(res.scalars().all()), int(total.scalar_one())
