import { useCallback, useEffect, useRef, useState } from "react";
import { AppState } from "react-native";
import * as Location from "expo-location";
import * as SecureStore from "expo-secure-store";
import { api } from "../shared/api";

/**
 * Передача геопозиции курьера, пока приложение открыто (задача 10).
 *
 * - только foreground: при уходе в фон подписка снимается, при возврате включается снова;
 * - в движении точки копятся каждые ~5 с, на стоянке — не чаще раза в 30 с;
 * - буфер в памяти + secure-store, отправка пакетом в /v1/tracking/points/batch,
 *   при обрыве сети точки остаются и уходят после восстановления;
 * - дублей нет: буфер очищается только после успешной отправки, сервер дополнительно
 *   отбрасывает повторы по (courier_id, recorded_at).
 */

type Point = { lat: number; lon: number; recorded_at: string };

export type TrackingInfo = {
  permission: "unknown" | "granted" | "denied";
  /** Сколько точек ждёт отправки (0 — всё отправлено) */
  pending: number;
};

const BUFFER_KEY = "track_points_buffer";
const MAX_BUFFER = 200; // больше держим только при долгом офлайне; при переполнении теряем самые старые
const WATCH_INTERVAL_MS = 5000; // опрос; на стоянке фильтруем до одного раза в 30 с
const STATIONARY_MIN_MS = 30_000;
const MOVING_SPEED_MPS = 1; // > 1 м/с (~3,6 км/ч) считаем движением
const FLUSH_EVERY_MS = 15_000;
const FLUSH_MIN_POINTS = 5;

const keyOf = (p: Point) => p.recorded_at;

const isPoint = (p: unknown): p is Point =>
  !!p &&
  typeof p === "object" &&
  typeof (p as Point).lat === "number" &&
  typeof (p as Point).lon === "number" &&
  typeof (p as Point).recorded_at === "string";

async function loadBuffer(): Promise<Point[]> {
  try {
    const raw = await SecureStore.getItemAsync(BUFFER_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter(isPoint) : [];
  } catch {
    return [];
  }
}

async function saveBuffer(points: Point[]) {
  try {
    await SecureStore.setItemAsync(BUFFER_KEY, JSON.stringify(points));
  } catch {
    // не удалось сохранить на диск — буфер остаётся в памяти и отправится, пока приложение живо
  }
}

export function useCourierTracking(enabled: boolean): TrackingInfo {
  const [permission, setPermission] = useState<TrackingInfo["permission"]>("unknown");
  const [pending, setPending] = useState(0);
  const [appActive, setAppActive] = useState(AppState.currentState === "active");

  const buffer = useRef<Point[]>([]);
  const lastAccepted = useRef(0);
  const lastFlush = useRef(0);
  const flushing = useRef(false);

  const flush = useCallback(async () => {
    if (flushing.current) return;
    const batch = buffer.current.slice(0, MAX_BUFFER);
    if (batch.length === 0) return;
    flushing.current = true;
    lastFlush.current = Date.now();
    try {
      await api.trackingBatch(batch);
      const sent = new Set(batch.map(keyOf));
      buffer.current = buffer.current.filter((p) => !sent.has(keyOf(p)));
      setPending(buffer.current.length);
      await saveBuffer(buffer.current);
    } catch {
      // нет сети: точки остаются в буфере до следующей точки или возврата в приложение
    } finally {
      flushing.current = false;
    }
  }, []);

  // Восстановить буфер после прошлого запуска и дослать застрявшие точки
  useEffect(() => {
    void loadBuffer().then((saved) => {
      if (saved.length === 0) return;
      buffer.current = [...saved, ...buffer.current];
      setPending(buffer.current.length);
      void flush();
    });
  }, [flush]);

  // Только пока приложение открыто: в фоне подписка снимается, при возврате точки досылаются
  useEffect(() => {
    const sub = AppState.addEventListener("change", (state) => {
      const active = state === "active";
      setAppActive(active);
      if (active) void flush();
    });
    return () => sub.remove();
  }, [flush]);

  useEffect(() => {
    if (!enabled || !appActive) return;
    let cancelled = false;
    let sub: Location.LocationSubscription | null = null;

    const onPosition = (loc: Location.LocationObject) => {
      const now = Date.now();
      const moving = (loc.coords.speed ?? 0) > MOVING_SPEED_MPS;
      if (!moving && now - lastAccepted.current < STATIONARY_MIN_MS) return; // стоянка: не чаще раза в 30 с
      lastAccepted.current = now;

      const point: Point = {
        lat: Number(loc.coords.latitude.toFixed(6)),
        lon: Number(loc.coords.longitude.toFixed(6)),
        recorded_at: new Date(loc.timestamp).toISOString(),
      };
      if (buffer.current.some((p) => keyOf(p) === keyOf(point))) return; // дубль того же замера
      buffer.current = [...buffer.current.slice(-(MAX_BUFFER - 1)), point];
      setPending(buffer.current.length);
      void saveBuffer(buffer.current);
      if (buffer.current.length >= FLUSH_MIN_POINTS || now - lastFlush.current >= FLUSH_EVERY_MS) void flush();
    };

    void (async () => {
      try {
        const perm = await Location.requestForegroundPermissionsAsync();
        if (cancelled) return;
        setPermission(perm.granted ? "granted" : "denied");
        if (!perm.granted) return;
        sub = await Location.watchPositionAsync(
          { accuracy: Location.Accuracy.Balanced, distanceInterval: 0, timeInterval: WATCH_INTERVAL_MS },
          onPosition,
        );
        if (cancelled) sub.remove();
      } catch {
        if (!cancelled) setPermission("denied");
      }
    })();

    return () => {
      cancelled = true;
      sub?.remove();
    };
  }, [enabled, appActive, flush]);

  return { permission, pending };
}
