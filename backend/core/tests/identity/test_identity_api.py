"""Интеграционные тесты модуля identity: полный цикл JWT через TestClient.

Без реальной БД: сессия подменяется in-memory SQLite (async), где
создаются таблицы users/couriers. Проверяются сценарии ревью:
регистрация с новыми политиками, login, /me с новыми полями, 401 без
токена (не 403!), refresh с ротацией, logout с инвалидацией refresh.

Запуск из корня core: JWT_SECRET и DATABASE_URL задаются в conftest.py.
"""
import jwt as pyjwt
import pytest
from fastapi.testclient import TestClient

from app.config import ACCESS_TTL_MINUTES, JWT_SECRET, REFRESH_TTL_MINUTES

REGISTER = {
    "name": "Иван",
    "email": "ivan@example.com",
    "phone": "+79111234567",
    "password": "SuperPassword123",
    "role": "courier",
}


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _payload(token: str) -> dict:
    return pyjwt.decode(token, JWT_SECRET, algorithms=["HS256"])


class TestRegister:
    def test_register_returns_tokens_and_expires_in(self, client):
        r = client.post("/v1/auth/register", json=REGISTER)
        assert r.status_code == 201
        body = r.json()
        assert body["token_type"] == "bearer"
        # Ревью: мобильный клиент ждёт expires_in в мс.
        assert body["expires_in"] == ACCESS_TTL_MINUTES * 60 * 1000
        assert body["refresh_expires_in"] == REFRESH_TTL_MINUTES * 60 * 1000
        # Токены валидны и правильно типизированы.
        assert _payload(body["access_token"])["typ"] == "access"
        assert _payload(body["refresh_token"])["typ"] == "refresh"
        # Пара токенов курьера несёт courier_id claim.
        assert _payload(body["access_token"])["role"] == "courier"

    def test_register_courier_pending_with_profile(self, client):
        """Репорт Паши, план М1: курьер — «Ожидает подтверждения» (pending)
        и с профилем core.couriers ОДНОЙ транзакцией регистрации: courier_id
        есть уже в токене регистрации, без повторного логина."""
        tokens = client.post("/v1/auth/register", json=REGISTER)
        assert tokens.status_code == 201
        claim = _payload(tokens.json()["access_token"])
        assert claim["courier_id"] is not None

        me = client.get("/v1/auth/me",
                        headers=_bearer(tokens.json()["access_token"]))
        assert me.status_code == 200
        body = me.json()
        assert body["role"] == "courier"
        assert body["status"] == "pending"  # «Ожидает подтверждения»

        # Профиль создан с дефолтами approve: вне смены, лимит 10.
        from sqlalchemy import select

        from app.db import models
        from app.db.session import AsyncSessionLocal

        async def profile_row():
            async with AsyncSessionLocal() as s:
                return (
                    await s.execute(
                        select(models.Courier).where(
                            models.Courier.user_id == int(claim["sub"]))
                    )
                ).scalar_one()

        import asyncio
        profile = asyncio.run(profile_row())
        assert profile.id == claim["courier_id"]
        assert profile.shift_status.value == "off"
        assert profile.max_active_orders == 10

    def test_register_client_active_without_profile(self, client):
        """Клиент — сразу «Активна», без профиля курьера и без claim."""
        tokens = client.post("/v1/auth/register", json={
            **REGISTER, "email": "maria@example.com", "role": "client",
        })
        assert tokens.status_code == 201
        claim = _payload(tokens.json()["access_token"])
        assert "courier_id" not in claim

        me = client.get("/v1/auth/me",
                        headers=_bearer(tokens.json()["access_token"]))
        assert me.json()["status"] == "active"
        assert me.json()["role"] == "client"

    def test_register_duplicate_email_409(self, client):
        client.post("/v1/auth/register", json=REGISTER)
        r = client.post("/v1/auth/register", json={**REGISTER, "phone": "+79119990001"})
        assert r.status_code == 409
        assert r.json()["detail"] == "Пользователь с таким email уже существует"

    def test_register_duplicate_phone_409(self, client):
        client.post("/v1/auth/register", json=REGISTER)
        r = client.post("/v1/auth/register", json={**REGISTER, "email": "other@example.com"})
        assert r.status_code == 409
        assert r.json()["detail"] == "Пользователь с таким телефоном уже существует"

    @pytest.mark.parametrize(
        ("second_email", "second_phone", "expected_detail"),
        [
            ("ivan@example.com", "+79119990002",
             "Пользователь с таким email уже существует"),
            ("other@example.com", "+79111234567",
             "Пользователь с таким телефоном уже существует"),
        ],
    )
    def test_register_duplicate_race_integrity_error_409(
        self, client, monkeypatch, second_email, second_phone, expected_detail
    ):
        """Гонка: предпроверки не увидели дубль, INSERT упал на unique constraint."""
        assert client.post("/v1/auth/register", json=REGISTER).status_code == 201

        from app.modules.identity.repository import UserRepository

        async def _not_found(self, value):
            return None

        monkeypatch.setattr(UserRepository, "get_user_by_email", _not_found)
        monkeypatch.setattr(UserRepository, "get_user_by_phone", _not_found)

        r = client.post("/v1/auth/register", json={
            **REGISTER, "email": second_email, "phone": second_phone,
        })
        assert r.status_code == 409
        assert r.json()["detail"] == expected_detail

    def test_register_weak_password_422(self, client):
        r = client.post("/v1/auth/register", json={**REGISTER, "password": "short1"})
        assert r.status_code == 422

    def test_register_password_8_chars_201(self, client):
        """Репорт Паши: минимум 8 (приложение и план), не 12 — пароль ровно
        из 8 символов с буквами и цифрой проходит регистрацию."""
        r = client.post("/v1/auth/register", json={
            **REGISTER, "email": "petr@example.com",
            "phone": "+79119998877", "password": "passw0rd",
        })
        assert r.status_code == 201

    def test_register_bad_email_422(self, client):
        # user@domain без TLD — старый код это пропускал.
        r = client.post("/v1/auth/register", json={**REGISTER, "email": "user@domain"})
        assert r.status_code == 422


class TestLogin:
    def test_login_ok(self, client):
        client.post("/v1/auth/register", json=REGISTER)
        r = client.post("/v1/auth/login", json={
            "email": "ivan@example.com", "password": "SuperPassword123"})
        assert r.status_code == 200
        assert r.json()["expires_in"] > 0

    def test_login_wrong_password_401(self, client):
        client.post("/v1/auth/register", json=REGISTER)
        r = client.post("/v1/auth/login", json={
            "email": "ivan@example.com", "password": "TotallyWrong999"})
        assert r.status_code == 401
        assert r.json()["detail"] == "Invalid credentials"

    def test_login_unknown_email_401(self, client):
        r = client.post("/v1/auth/login", json={
            "email": "ghost@example.com", "password": "Whatever123"})
        assert r.status_code == 401


class TestMe:
    def test_me_returns_status_and_created_at(self, client):
        tokens = client.post("/v1/auth/register", json=REGISTER).json()
        r = client.get("/v1/auth/me", headers=_bearer(tokens["access_token"]))
        assert r.status_code == 200
        body = r.json()
        # Ревью: UI использует user.status («Ожидает подтверждения» у
        # курьера до одобрения — экран «Заявка на рассмотрении») и
        # user.created_at.
        assert body["status"] == "pending"
        assert body["created_at"] is not None
        assert body["role"] == "courier"

    def test_me_without_token_401(self, client):
        """Ревью: без токена должно быть 401, а не 403 (auto_error=False)."""
        r = client.get("/v1/auth/me")
        assert r.status_code == 401
        assert r.json()["detail"] == "JWT token is required"

    def test_me_garbage_token_401(self, client):
        r = client.get("/v1/auth/me", headers=_bearer("garbage.token.here"))
        assert r.status_code == 401

    def test_me_refresh_token_rejected_401(self, client):
        """Refresh-токеном нельзя ходить по API (typ=refresh)."""
        tokens = client.post("/v1/auth/register", json=REGISTER).json()
        r = client.get("/v1/auth/me", headers=_bearer(tokens["refresh_token"]))
        assert r.status_code == 401


class TestRefresh:
    def test_refresh_rotates_tokens(self, client):
        tokens = client.post("/v1/auth/register", json=REGISTER).json()
        r = client.post("/v1/auth/refresh",
                        json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 200
        new_tokens = r.json()
        assert new_tokens["access_token"] != tokens["access_token"]
        assert new_tokens["refresh_token"] != tokens["refresh_token"]

    def test_refreshed_old_refresh_is_dead(self, client):
        """Ротация: старый refresh после обновления не работает."""
        tokens = client.post("/v1/auth/register", json=REGISTER).json()
        client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        r = client.post("/v1/auth/refresh",
                        json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 401
        assert "revoked" in r.json()["detail"].lower()

    def test_refresh_with_access_token_401(self, client):
        """Access-токеном нельзя обновляться (typ=access)."""
        tokens = client.post("/v1/auth/register", json=REGISTER).json()
        r = client.post("/v1/auth/refresh",
                        json={"refresh_token": tokens["access_token"]})
        assert r.status_code == 401

    def test_refresh_garbage_401(self, client):
        r = client.post("/v1/auth/refresh", json={"refresh_token": "junk"})
        assert r.status_code == 401


class TestLogout:
    def test_logout_revokes_refresh(self, client):
        """Ревью: /logout с реальной инвалидацией, не заглушка."""
        tokens = client.post("/v1/auth/register", json=REGISTER).json()

        r = client.post("/v1/auth/logout",
                        json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 200
        assert r.json()["revoked"] is True

        # Refresh-токен мёртв: /refresh по нему больше не проходит.
        r = client.post("/v1/auth/refresh",
                        json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 401

    def test_logout_idempotent(self, client):
        tokens = client.post("/v1/auth/register", json=REGISTER).json()
        client.post("/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]})
        r = client.post("/v1/auth/logout",
                        json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 200
        assert r.json()["revoked"] is False
        assert r.json()["detail"] == "Already logged out"

    def test_logout_garbage_401(self, client):
        r = client.post("/v1/auth/logout", json={"refresh_token": "junk"})
        assert r.status_code == 401

    def test_logout_does_not_kill_access_on_other_devices(self, client):
        """Логаут одного refresh не отзывает access-токены — они короткоживущие."""
        tokens = client.post("/v1/auth/register", json=REGISTER).json()
        client.post("/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]})
        # Access продолжает работать до конца своего TTL.
        r = client.get("/v1/auth/me", headers=_bearer(tokens["access_token"]))
        assert r.status_code == 200
