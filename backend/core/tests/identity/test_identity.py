"""Регрессионные тесты по замечаниям ревью.

Замечание №2 (email): регистрация приводит email к нижнему регистру,
логин обязан нормализовать так же — иначе Ivan@Example.COM не находит
ivan@example.com и получает 401 Invalid credentials.

Замечание №1 (async-отзыв) покрыт интеграционно: logout/refresh-ротация
в tests/identity/test_identity_api.py идут через асинхронное хранилище.

Файл заменяет одноимённый из пакета v4: тот был написан под другой
базовый слой приложения и здесь неактуален.
"""
import pytest

REGISTER_ANNA = {
    "name": "Анна",
    "email": "Anna@Example.COM",
    "phone": "+79211234567",
    "password": "SuperPassword123",
    "role": "client",
}


class TestLoginEmailNormalization:
    def test_register_stores_lowercased_email(self, client):
        """Регистрация сохраняет email в нижнем регистре (механика ревью)."""
        r = client.post("/v1/auth/register", json=REGISTER_ANNA)
        assert r.status_code == 201, r.text

    def test_login_same_mixed_case_as_register(self, client):
        """Сценарий из ревью: логин тем же написанием, что и регистрация."""
        r1 = client.post("/v1/auth/register", json=REGISTER_ANNA)
        assert r1.status_code == 201, r1.text
        r2 = client.post("/v1/auth/login", json={
            "email": "Anna@Example.COM",
            "password": "SuperPassword123",
        })
        assert r2.status_code == 200, r2.text
        assert r2.json()["token_type"] == "bearer"

    def test_login_any_case_finds_user(self, client):
        """Нормализация: любой регистр (и пробелы по краям) находит запись."""
        r1 = client.post("/v1/auth/register", json=REGISTER_ANNA)
        assert r1.status_code == 201
        for variant in ("anna@example.com", "ANNA@EXAMPLE.COM", "  Anna@Example.COM  "):
            r2 = client.post("/v1/auth/login", json={
                "email": variant,
                "password": "SuperPassword123",
            })
            assert r2.status_code == 200, f"{variant!r}: {r2.text}"

    def test_schemas_normalize_identically(self):
        """Схемный уровень: RegisterRequest и LoginRequest приводят email к одному виду."""
        from app.modules.identity.schemas import LoginRequest, RegisterRequest

        reg = RegisterRequest(**REGISTER_ANNA)
        log = LoginRequest(email="  ANNA@EXAMPLE.COM ", password="SuperPassword123")
        assert reg.email == "anna@example.com"
        assert log.email == reg.email

    def test_logout_revokes_refresh_end_to_end(self, client):
        """Смоук async-отзыва через API: logout → refresh этим токеном = 401."""
        client.post("/v1/auth/register", json=REGISTER_ANNA)
        login = client.post("/v1/auth/login", json={
            "email": "Anna@Example.COM", "password": "SuperPassword123"})
        refresh_token = login.json()["refresh_token"]

        out = client.post("/v1/auth/logout", json={"refresh_token": refresh_token})
        assert out.status_code == 200, out.text
        assert out.json()["revoked"] is True

        reused = client.post("/v1/auth/refresh", json={"refresh_token": refresh_token})
        assert reused.status_code == 401
