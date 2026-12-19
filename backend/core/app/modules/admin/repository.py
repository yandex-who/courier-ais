"""
Слой данных модуля admin: доступ к схеме БД `core` (и только к ней).

Заявки, пользователи и партнёры. Мутации заказа при блокировке выполняет
OrderService (модуль orders — единственный, кто меняет заказ), поэтому
здесь заказов нет: только users/partners/профили и агрегаты для дашборда.
Профили курьеров читаются CourierRepository-ем модуля couriers — как это
делает OrderService (сервис работает с несколькими репозиториями схемы).
"""
from __future__ import annotations

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from common.enums import Role, ShiftStatus
from app.db.models import Courier, Partner, User


class AdminRepository:
    """Чтение users/partners для модерации; агрегаты для дашборда."""

    def __init__(self, session: AsyncSession):
        self.session = session

    # ------------------------------------------------------------------
    # Заявки курьеров: users role=courier 'pending' (или легаси без профиля)
    # ------------------------------------------------------------------

    @staticmethod
    def _pending_couriers_stmt():
        """Заявки курьеров на модерации.

        Новая заявка (план М1 + репорт Паши): регистрация курьера создаёт
        профиль core.couriers и ставит users.status='pending' — это и есть
        «Ожидает подтверждения»; одобрение меняет статус на 'active'.
        Легаси-заявки — созданные ДО правки регистрации: 'active' без
        профиля (профиль тогда был подтверждением); их approve создаёт
        профиль. Оба вида остаются в списке, чтобы при деплое не потерять
        ни одну заявку. Отклонённые ('rejected') и заблокированные
        ('blocked') в списке не показываются.
        """
        profile_exists = select(Courier.id).where(Courier.user_id == User.id)
        return (
            select(User)
            .where(User.role == Role.COURIER)
            .where(
                or_(
                    User.status == "pending",
                    and_(User.status == "active", ~profile_exists.exists()),
                )
            )
            .order_by(User.created_at.asc(), User.id.asc())
        )

    async def list_pending_couriers(self) -> list[User]:
        """Все заявки курьеров на модерации, старые первыми."""
        res = await self.session.execute(self._pending_couriers_stmt())
        return list(res.scalars().all())

    async def count_pending_couriers(self) -> int:
        """Сколько заявок курьеров ждут модерации (дашборд).

        Те же условия, что у списка заявок: 'pending' (новый формат)
        ИЛИ 'active' без профиля (легаси до правки регистрации).
        """
        count_stmt = (
            select(func.count())
            .select_from(User)
            .where(User.role == Role.COURIER)
            .where(
                or_(
                    User.status == "pending",
                    and_(
                        User.status == "active",
                        ~select(Courier.id)
                        .where(Courier.user_id == User.id)
                        .exists(),
                    ),
                )
            )
        )
        return int((await self.session.execute(count_stmt)).scalar_one())

    # ------------------------------------------------------------------
    # Пользователи (блокировка/разблокировка, модерация заявок)
    # ------------------------------------------------------------------

    async def get_user_for_update(self, user_id: int) -> User | None:
        """Пользователь по PK с блокировкой строки (SELECT ... FOR UPDATE).

        Для block/unblock и approve/reject: смена статуса не гоняется с
        параллельной модерацией того же пользователя (два админа, две
        вкладки). На SQLite FOR UPDATE игнорируется — целостность держит
        Postgres, тесты проверяют саму логику переходов.
        """
        res = await self.session.execute(
            select(User).where(User.id == user_id).with_for_update()
        )
        return res.scalar_one_or_none()

    # ------------------------------------------------------------------
    # Партнёры (модерация заявок + блокировка)
    # ------------------------------------------------------------------

    async def list_pending_partners(self) -> list[Partner]:
        """Заявки партнёров: status='pending', старые первыми."""
        res = await self.session.execute(
            select(Partner)
            .where(Partner.status == "pending")
            .order_by(Partner.created_at.asc(), Partner.id.asc())
        )
        return list(res.scalars().all())

    async def count_pending_partners(self) -> int:
        """Сколько заявок партнёров ждут модерации (дашборд)."""
        res = await self.session.execute(
            select(func.count())
            .select_from(Partner)
            .where(Partner.status == "pending")
        )
        return int(res.scalar_one())

    async def get_partner_for_update(self, partner_id: int) -> Partner | None:
        """Партнёр по PK с блокировкой строки (модерация не гоняется с
        параллельной блокировкой того же партнёра)."""
        res = await self.session.execute(
            select(Partner).where(Partner.id == partner_id).with_for_update()
        )
        return res.scalar_one_or_none()

    # ------------------------------------------------------------------
    # Агрегаты для дашборда
    # ------------------------------------------------------------------

    async def count_couriers_by_shift_status(self) -> dict[str, int]:
        """Курьеры по статусам смены, только «Активные» пользователи.

        JOIN core.users: заблокированный админом курьер не должен
        считаться «свободным» на дашборде — он не кандидат (тот же
        фильтр, что у list_on_shift_active в /internal/couriers/available).
        Ключи — значения ShiftStatus (free/busy/off), отсутствующие — 0.
        """
        res = await self.session.execute(
            select(Courier.shift_status, func.count())
            .join(User, Courier.user_id == User.id)
            .where(User.status == "active")
            .group_by(Courier.shift_status)
        )
        counts: dict[str, int] = {}
        for shift_status, cnt in res.all():
            key = shift_status.value if hasattr(shift_status, "value") else shift_status
            counts[key] = int(cnt)
        # Явные нули по всем значениям: дашборду не нужно угадывать,
        # каких курьеров «нет», а каких «ноль».
        for status_value in (s.value for s in ShiftStatus):
            counts.setdefault(status_value, 0)
        return counts
