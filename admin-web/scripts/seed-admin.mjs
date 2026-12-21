#!/usr/bin/env node
// Создаёт администратора через публичный POST /v1/auth/register (role=admin).
// В бэкенде отдельного seed-скрипта нет, поэтому для локальной разработки
// используем этот помощник:
//
//   npm run seed:admin
//
// Переменные окружения:
//   API_URL=http://localhost:8088  (по умолчанию)
//   ADMIN_EMAIL=admin@example.com
//   ADMIN_PASSWORD=Admin12345
//   ADMIN_NAME=Администратор
//   ADMIN_PHONE=+79990000000

const apiUrl = (process.env.API_URL || "http://localhost:8088").replace(/\/$/, "");
const email = process.env.ADMIN_EMAIL || "admin@example.com";
const password = process.env.ADMIN_PASSWORD || "Admin12345";
const name = process.env.ADMIN_NAME || "Администратор";
const phone = process.env.ADMIN_PHONE || "+79990000000";

async function main() {
  let res;
  try {
    res = await fetch(`${apiUrl}/v1/auth/register`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ name, email, phone, password, role: "admin" }),
    });
  } catch {
    console.error(`Нет связи с ${apiUrl}. Поднимите стек: docker compose up --build -d`);
    process.exit(1);
  }

  if (res.status === 201) {
    console.log(`Администратор создан: ${email} / ${password}`);
    return;
  }

  let body = null;
  try {
    body = await res.json();
  } catch {
    // ignore
  }

  if (res.status === 409) {
    console.log(`Пользователь уже существует (${body?.detail || "email или телефон заняты"}).`);
    console.log(`Вход использует ранее заданный пароль для ${email}.`);
    return;
  }

  console.error(`Не удалось создать администратора: ${res.status} ${body?.detail || ""}`);
  process.exit(1);
}

main();
