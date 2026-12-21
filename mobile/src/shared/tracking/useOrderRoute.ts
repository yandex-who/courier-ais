import { useCallback, useState } from "react";
import { useFocusEffect } from "@react-navigation/native";
import { api, Schemas } from "../api";
import { ApiError } from "../api/client";

/**
 * Маршрут курьера по заказу (геометрия OSRM из dispatch) для карты.
 * 404 — штатное «маршрут ещё не построен / курьер не назначен» (route=null,
 * без ошибки). Остальные сбои не ломают карту: она покажет прямую A–B.
 */
export function useOrderRoute(
  orderId: number,
  enabled: boolean,
  refreshKey?: string | number | null,
): { route: Schemas["OrderRouteResponse"] | null; error: string | null } {
  const [route, setRoute] = useState<Schemas["OrderRouteResponse"] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useFocusEffect(
    useCallback(() => {
      let cancelled = false;
      if (!enabled) {
        setRoute(null);
        setError(null);
        return;
      }

      api
        .orderRoute(orderId)
        .then((r) => {
          if (cancelled) return;
          setRoute(r);
          setError(null);
        })
        .catch((e: unknown) => {
          if (cancelled) return;
          if (e instanceof ApiError && e.status === 404) {
            setRoute(null);
            setError(null);
            return;
          }
          setError("Маршрут временно недоступен");
        });

      return () => {
        cancelled = true;
      };
    }, [orderId, enabled, refreshKey]),
  );

  return { route, error };
}
