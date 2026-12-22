import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// Dev-сервер Vite отдаёт только статику панели. Запросы к API идут
// относительными адресами (/v1/..., /ws/...) и проксируются в Nginx —
// поэтому CORS не нужен, а в коде нет абсолютного адреса бэкенда.
//
// Адрес Nginx берётся так:
//   1. VITE_PROXY_TARGET из admin-web/.env — если задан явно;
//   2. иначе — http://localhost:<HTTP_PORT> из корневого .env (8088 и т.п.);
//   3. иначе — http://localhost (порт 80 по умолчанию).
// WS-адрес вычисляется из HTTP-адреса автоматически.
export default defineConfig(({ mode }) => {
  const localEnv = loadEnv(mode, ".", "");
  const rootEnv = loadEnv(mode, "..", "");
  const rootPort = (rootEnv.HTTP_PORT ?? "").trim();
  const fallbackTarget = rootPort ? `http://localhost:${rootPort}` : "http://localhost";
  const httpTarget = (localEnv.VITE_PROXY_TARGET || "").trim() || fallbackTarget;
  const wsTarget =
    (localEnv.VITE_WS_PROXY_TARGET || "").trim() || httpTarget.replace(/^http/, "ws");

  return {
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        "/v1": { target: httpTarget, changeOrigin: true },
        "/ws": { target: wsTarget, ws: true, changeOrigin: true },
        "/health": { target: httpTarget, changeOrigin: true },
      },
    },
  };
});
