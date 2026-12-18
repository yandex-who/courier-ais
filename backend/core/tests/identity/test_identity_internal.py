"""Внутренняя ручка identity: GET /internal/users/{user_id}/contacts (notify).

Контракт (требования notify, internal-api v0):
- 200 {"email": ..., "device_token": null} — по users.id из событий
  (client_id / courier_user_id — это core.users.id);
- 404 — пользователь не найден;
- email и device_token могут быть null (device_token хранить пока негде —
  отдаём null, push-строки пропускаются, e-mail работает);
- ручка внутренняя, без JWT, как остальные /internal/*.
"""
from __future__ import annotations

from fastapi.testclient import TestClient


def _register(client: TestClient, name: str, email: str, phone: str, role: str):
    r = client.post("/v1/auth/register", json={
        "name": name, "email": email, "phone": phone,
        "password": "SuperPassword123", "role": role,
    })
    assert r.status_code == 201, r.text
    return r.json()


def _user_id_of(token: str) -> int:
    import jwt as pyjwt
    from app.config import JWT_SECRET
    return int(pyjwt.decode(token, JWT_SECRET, algorithms=["HS256"])["sub"])


class TestUserContacts:
    def test_contacts_by_user_id(self, client):
        """user_id — users.id (sub из JWT), email совпадает, device_token null."""
        tok = _register(client, "Мария", "maria@example.com", "+79117770001", "client")["access_token"]
        uid = _user_id_of(tok)

        r = client.get(f"/internal/users/{uid}/contacts")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body == {"email": "maria@example.com", "device_token": None}

    def test_contacts_for_courier_user_id(self, client):
        """notify ходит сюда и с courier_user_id из событий — это тоже users.id."""
        tok = _register(client, "Иван", "ivan@example.com", "+79111234567", "courier")["access_token"]
        uid = _user_id_of(tok)

        r = client.get(f"/internal/users/{uid}/contacts")
        assert r.status_code == 200
        assert r.json()["email"] == "ivan@example.com"
        assert r.json()["device_token"] is None  # push-токена пока нет — null

    def test_missing_user_404(self, client):
        r = client.get("/internal/users/999999/contacts")
        assert r.status_code == 404

    def test_no_jwt_required(self, client):
        """Ручка внутренняя: без Authorization-заголовка отвечает 200/404, не 401."""
        tok = _register(client, "Пётр", "petr@example.com", "+79119876543", "client")["access_token"]
        uid = _user_id_of(tok)

        r = client.get(f"/internal/users/{uid}/contacts")  # без headers
        assert r.status_code == 200
