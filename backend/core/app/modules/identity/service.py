"""Слой логики модуля identity: аутентификация и жизненный цикл токенов.

Ключевые решения (по замечаниям ревью):
- секрет берётся из app.config (обязательная env-переменная JWT_SECRET,
  никакого дефолтного значения — при отсутствии сервис не стартует);
- refresh-токен имеет typ=refresh и свой TTL (30 дней по умолчанию),
  раньше он молча урезался до 24 часов потолком access-функции;
- при каждом входе/обновлении выпускается ПАРА токенов с ротацией
  refresh (старый отзывается после выдачи нового);
- logout отзывает refresh-токен по jti до истечения его срока;
- в токен курьера кладётся courier_id (id профиля в core.couriers),
  чтобы модулю couriers не нужен был маппинг users.id -> couriers.id
  на каждый запрос (DB-fallback сохранён для старых токенов). Профиль
  создаётся при регистрации (план М1: заявка курьера сразу с профилем
  и статусом 'pending'), поэтому courier_id есть уже в токенах
  регистрации;
"""
from __future__ import annotations

from datetime import timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import (
    ACCESS_TTL_MINUTES,
    JWT_SECRET,
    REFRESH_TTL_MINUTES,
)
from app.db.models import User
from app.modules.identity.repository import UserRepository
from app.modules.identity.schemas import (
    LoginRequest,
    LogoutResponse,
    MeResponse,
    RegisterRequest,
    TokenResponse,
)
from app.modules.identity.security import verify_password
from common.revocation import RevocationStore
from common.security import (
    TokenData,
    TokenError,
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
)


class IdentityError(ValueError):
    """Ошибка аутентификации; api-слой мапит её в 400/401."""


class IdentityConflictError(IdentityError):
    """Конфликт уникальности при регистрации (email/телефон заняты) → 409."""


# Понятные пользователю сообщения (мобильное приложение показывает detail как есть).
EMAIL_ALREADY_EXISTS = "Пользователь с таким email уже существует"
PHONE_ALREADY_EXISTS = "Пользователь с таким телефоном уже существует"


def _duplicate_detail(exc: IntegrityError) -> str | None:
    """Определить по нарушенному constraint, какое поле уже занято.

    Postgres/asyncpg кладёт имя ограничения в orig.constraint_name
    (uq_users_email/uq_users_phone), SQLite — в текст ошибки
    («UNIQUE constraint failed: users.phone»). Проверяем оба варианта.
    """
    orig = getattr(exc, "orig", exc)
    constraint = getattr(orig, "constraint_name", "") or ""
    text = f"{constraint} {orig}".lower()
    if "phone" in text:
        return PHONE_ALREADY_EXISTS
    if "email" in text:
        return EMAIL_ALREADY_EXISTS
    return None


class IdentityService:
    """Сервис для аутентификации."""

    def __init__(self, session: AsyncSession, revocation: RevocationStore):
        self.session = session
        self.user_repo = UserRepository(session)
        self.revocation = revocation

    # ------------------------------------------------------------------
    # Выпуск пары токенов
    # ------------------------------------------------------------------

    async def _issue_tokens(self, user: User) -> TokenResponse:
        """Выпустить пару access+refresh для пользователя.

        expires_in / refresh_expires_in — в миллисекундах, как ожидает
        мобильный клиент.
        """
        courier_id = None
        if user.role == "courier":
            courier_id = await self.user_repo.get_courier_profile_id(user.id)

        access = create_access_token(
            user.id, user.role, JWT_SECRET,
            ttl_minutes=ACCESS_TTL_MINUTES, courier_id=courier_id,
        )
        refresh = create_refresh_token(
            user.id, user.role, JWT_SECRET,
            ttl_minutes=REFRESH_TTL_MINUTES, courier_id=courier_id,
        )
        return TokenResponse(
            access_token=access,
            refresh_token=refresh,
            token_type="bearer",
            expires_in=ACCESS_TTL_MINUTES * 60 * 1000,
            refresh_expires_in=REFRESH_TTL_MINUTES * 60 * 1000,
        )

    # ------------------------------------------------------------------
    # Регистрация / вход
    # ------------------------------------------------------------------

    async def register(self, req: RegisterRequest) -> TokenResponse:
        """Регистрация нового пользователя.

        Клиент — сразу «Активна»; курьер — «Ожидает подтверждения»
        (users.status='pending') и с профилем core.couriers одной
        транзакцией (план М1). Логин для pending разрешён: приложение по
        /v1/auth/me видит status='pending' и показывает экран «Заявка на
        рассмотрении», а курьерские роуты до одобрения админом отвечают
        403 (guard в couriers/api.get_current_courier).
        """
        existing = await self.user_repo.get_user_by_email(req.email)
        if existing:
            raise IdentityConflictError(EMAIL_ALREADY_EXISTS)
        existing = await self.user_repo.get_user_by_phone(req.phone)
        if existing:
            raise IdentityConflictError(PHONE_ALREADY_EXISTS)

        try:
            user = await self.user_repo.create_user(req)
        except IntegrityError as exc:
            # Гонка двух одновременных регистраций: предпроверки прошли,
            # но INSERT упал на uq_users_email/uq_users_phone.
            await self.session.rollback()
            detail = _duplicate_detail(exc)
            if detail is not None:
                raise IdentityConflictError(detail) from exc
            raise
        return await self._issue_tokens(user)

    async def login(self, req: LoginRequest) -> TokenResponse:
        """Вход в систему. Одинаковое сообщение об ошибке для всех случаев,
        чтобы не раскрывать, существует ли email."""
        user = await self.user_repo.get_user_by_email(req.email)
        if not user or not verify_password(req.password, user.password_hash):
            raise IdentityError("Invalid credentials")
        return await self._issue_tokens(user)

    # ------------------------------------------------------------------
    # Профиль
    # ------------------------------------------------------------------

    async def me(self, user_id: int) -> MeResponse:
        """Профиль текущего пользователя (со status и created_at)."""
        user = await self.user_repo.get_user_by_id(user_id)
        if not user:
            raise IdentityError("User not found")
        return MeResponse(
            id=user.id,
            name=user.name,
            email=user.email,
            phone=user.phone,
            role=user.role.value if hasattr(user.role, "value") else user.role,
            status=user.status,
            created_at=user.created_at,
        )

    # ------------------------------------------------------------------
    # Refresh (ротация) и logout (инвалидация)
    # ------------------------------------------------------------------

    async def refresh_tokens(self, refresh_token: str) -> TokenResponse:
        """Обновить пару токенов по refresh-токену.

        Ротация: предъявленный refresh проверяется (typ=refresh, не отозван),
        затем отзывается, а пользователю выдаётся новая пара.
        Access-токен здесь не принимается (typ=access -> Invalid refresh token).
        """
        token_data = await self._decode_refresh_checked(refresh_token)

        user = await self.user_repo.get_user_by_id(token_data.user_id)
        if not user:
            raise IdentityError("User not found")

        new_tokens = await self._issue_tokens(user)

        # Ротация: старый refresh больше не работает.
        await self._revoke_by_token_data(token_data)
        return new_tokens

    async def logout(self, refresh_token: str) -> LogoutResponse:
        """Выход: отозвать предъявленный refresh-токен.

        Повторный logout тем же токеном — идемпотентный ответ revoked=False
        (токен уже мёртв), а не ошибка: так безопаснее для UX logout-кнопки.
        """
        try:
            token_data = decode_refresh_token(refresh_token, JWT_SECRET)
        except TokenError:
            raise IdentityError("Invalid refresh token")

        if await self.revocation.is_revoked(token_data.jti):
            return LogoutResponse(revoked=False, detail="Already logged out")

        await self._revoke_by_token_data(token_data)
        return LogoutResponse(revoked=True, detail="Logged out")

    # ------------------------------------------------------------------
    # Внутренние хелперы
    # ------------------------------------------------------------------

    async def _decode_refresh_checked(self, refresh_token: str) -> TokenData:
        """Проверить refresh: подпись, typ=refresh, не отозван."""
        try:
            token_data = decode_refresh_token(refresh_token, JWT_SECRET)
        except TokenError:
            raise IdentityError("Invalid refresh token")
        if not token_data.jti or await self.revocation.is_revoked(token_data.jti):
            # Отозванный refresh — попытка повторного использования.
            raise IdentityError("Refresh token revoked")
        return token_data

    async def _revoke_by_token_data(self, token_data: TokenData) -> None:
        """Запомнить jti как отозванный до истечения exp токена.

        Контракт хранилища асинхронный (ревью): Redis-клиент — redis.asyncio,
        revoke/is_revoked — корутины; синхронный вызов молча терял отзыв,
        а bool(coroutine) объявлял любой токен отозванным.
        """
        if token_data.jti and token_data.expires_at is not None:
            ttl = (token_data.expires_at - datetime_now()).total_seconds()
            await self.revocation.revoke(token_data.jti, max(int(ttl), 0))


def datetime_now():
    """Теперь (UTC). Вынесено для подмены в тестах."""
    from datetime import datetime
    return datetime.now(timezone.utc)
