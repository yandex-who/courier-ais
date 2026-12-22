import { useEffect, useState } from "react";
import { getAccessToken } from "../api/client";

export type CourierPosition = {
  lat: number;
  lon: number;
  recorded_at: string;
};

export type PositionConnection =
  | "idle"
  | "connecting"
  | "waiting"
  | "live"
  | "closed"
  | "error";

type OrderPositionState = {
  position: CourierPosition | null;
  connection: PositionConnection;
  error: string | null;
};

const RECONNECT_DELAY_MS = 10_000;

/**
 * Живая позиция курьера по заказу через WebSocket /ws/orders/{id}/position.
 * При обрыве (кроме финального статуса и 1008) переподключается раз в 10 с.
 */
export function useOrderPosition(
  orderId: number | null | undefined,
  enabled = true,
): OrderPositionState {
  const [state, setState] = useState<OrderPositionState>({
    position: null,
    connection: "idle",
    error: null,
  });

  useEffect(() => {
    setState({ position: null, connection: "idle", error: null });
    if (!enabled || !orderId) return;

    let stopped = false;
    let socket: WebSocket | null = null;
    let reconnectTimer: number | undefined;

    const scheduleReconnect = () => {
      window.clearTimeout(reconnectTimer);
      reconnectTimer = window.setTimeout(() => {
        if (!stopped) connect();
      }, RECONNECT_DELAY_MS);
    };

    const connect = () => {
      if (stopped) return;
      const token = getAccessToken();
      if (!token) {
        setState((prev) => ({
          ...prev,
          connection: "error",
          error: "Нет токена авторизации",
        }));
        return;
      }

      setState((prev) => ({
        ...prev,
        connection: prev.connection === "live" ? prev.connection : "connecting",
        error: null,
      }));

      const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
      const url = `${protocol}//${window.location.host}/ws/orders/${orderId}/position?token=${encodeURIComponent(token)}`;

      try {
        socket = new WebSocket(url);
      } catch {
        scheduleReconnect();
        return;
      }

      socket.onmessage = (event) => {
        if (stopped) return;
        try {
          const msg = JSON.parse(String(event.data)) as {
            type?: string;
            lat?: number;
            lon?: number;
            recorded_at?: string;
          };
          if (
            msg.type === "position" &&
            typeof msg.lat === "number" &&
            typeof msg.lon === "number"
          ) {
            setState({
              position: {
                lat: msg.lat,
                lon: msg.lon,
                recorded_at: msg.recorded_at ?? new Date().toISOString(),
              },
              connection: "live",
              error: null,
            });
          } else if (msg.type === "waiting") {
            setState((prev) => ({ ...prev, connection: "waiting" }));
          }
          // ping — heartbeat сервера, отвечать не обязательно.
        } catch {
          // Некорректный кадр игнорируем.
        }
      };

      socket.onerror = () => {
        // Подробности придут в onclose; там решим, переподключаться ли.
      };

      socket.onclose = (event) => {
        if (stopped) return;
        if (event.code === 1000) {
          setState((prev) => ({ ...prev, connection: "closed" }));
          return;
        }
        if (event.code === 1008) {
          setState((prev) => ({
            ...prev,
            connection: "error",
            error: event.reason || "Нет доступа к позиции этого заказа",
          }));
          return;
        }
        if (event.code === 4001) {
          setState((prev) => ({ ...prev, connection: "waiting" }));
          scheduleReconnect();
          return;
        }
        scheduleReconnect();
      };
    };

    connect();

    return () => {
      stopped = true;
      window.clearTimeout(reconnectTimer);
      if (socket) {
        socket.onmessage = null;
        socket.onerror = null;
        socket.onclose = null;
        socket.close();
      }
    };
  }, [orderId, enabled]);

  return state;
}
