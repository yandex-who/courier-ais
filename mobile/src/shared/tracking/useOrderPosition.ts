import { useEffect, useState } from "react";
import { API_URL } from "../config";
import { getAccessToken } from "../api/client";

/**
 * Положение курьера по заказу через WebSocket `/ws/orders/{order_id}/position`
 * (контракт — docs/websocket.md). Переподключается с backoff, при 1000 (заказ
 * завершён) и 1008 (нет доступа) больше не пытается.
 */

export type CourierPosition = { lat: number; lon: number; recordedAt: string };

export type TrackStatus = "connecting" | "waiting" | "live" | "unavailable" | "finished" | "unauthorized";

const MAX_DELAY_MS = 15_000;

function socketUrl(orderId: number): string | null {
  const token = getAccessToken();
  if (!token) return null;
  const base = API_URL.replace(/^http/, "ws");
  return `${base}/ws/orders/${orderId}/position?token=${encodeURIComponent(token)}`;
}

export function useOrderPosition(orderId: number, enabled: boolean): { position: CourierPosition | null; status: TrackStatus } {
  const [position, setPosition] = useState<CourierPosition | null>(null);
  const [status, setStatus] = useState<TrackStatus>("connecting");

  useEffect(() => {
    setPosition(null);
    if (!enabled) {
      setStatus("finished");
      return;
    }

    let closed = false;
    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let attempt = 0;

    const retry = (delayMs: number) => {
      if (closed) return;
      timer = setTimeout(connect, delayMs);
    };

    const connect = () => {
      if (closed) return;
      const url = socketUrl(orderId);
      if (!url) {
        setStatus("unauthorized");
        return;
      }
      setStatus((prev) => (prev === "live" || prev === "waiting" ? prev : "connecting"));
      ws = new WebSocket(url);

      ws.onopen = () => {
        attempt = 0;
      };

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(String(event.data)) as {
            type?: string;
            lat?: number;
            lon?: number;
            recorded_at?: string;
          };
          if (msg.type === "position" && typeof msg.lat === "number" && typeof msg.lon === "number") {
            setPosition({ lat: msg.lat, lon: msg.lon, recordedAt: msg.recorded_at ?? new Date().toISOString() });
            setStatus("live");
          } else if (msg.type === "waiting") {
            setStatus("waiting");
          }
        } catch {
          // мусорный кадр игнорируем: экран не должен ломаться
        }
      };

      ws.onclose = (event) => {
        ws = null;
        if (closed) return;
        if (event.code === 1000) {
          setStatus("finished"); // заказ завершён: не переподключаемся
          return;
        }
        if (event.code === 1008) {
          setStatus("unauthorized"); // токен/права: сообщение на экране, без циклов
          return;
        }
        if (event.code === 4001) {
          setStatus("waiting"); // курьер ещё не назначен: ждём и пробуем редко
          retry(10_000);
          return;
        }
        if (event.code === 1011) setStatus("unavailable");
        const delay = Math.min(MAX_DELAY_MS, 1000 * 2 ** Math.min(attempt, 4));
        attempt += 1;
        retry(delay);
      };

      ws.onerror = () => {
        // onclose придёт следом и решит, переподключаться ли
      };
    };

    connect();

    return () => {
      closed = true;
      if (timer) clearTimeout(timer);
      ws?.close();
    };
  }, [orderId, enabled]);

  return { position, status };
}
