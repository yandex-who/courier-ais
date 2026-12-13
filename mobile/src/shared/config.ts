// Адрес бэкенда задаётся в одном месте. Переопределяется переменными в mobile/.env.local
// (файл в Git не попадает):
//   EXPO_PUBLIC_API_HOST=192.168.0.10   — адрес компьютера (см. таблицу в README)
//   EXPO_PUBLIC_USE_MOCK=false          — ходить в живой бэкенд вместо Prism
//
// Эмулятор Android — 10.0.2.2, симулятор iOS — localhost,
// реальный телефон — IP компьютера в локальной сети.
const HOST = process.env.EXPO_PUBLIC_API_HOST ?? "localhost";

// true — Prism (npm run mock) по docs/openapi/core.json, false — живой core через Nginx
export const USE_MOCK = (process.env.EXPO_PUBLIC_USE_MOCK ?? "true") === "true";

const MOCK_PORT = 4010;

export const API_URL = USE_MOCK ? `http://${HOST}:${MOCK_PORT}` : `http://${HOST}`;
