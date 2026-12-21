import { useEffect, useState } from "react";
import { ApiError } from "../api/client";
import { fetchOrderRoute } from "../api/admin";
import type { OrderRouteResponse } from "../api/types";

export type OrderRouteState = {
  route: OrderRouteResponse | null;
  loading: boolean;
  error: string | null;
};

/**
 * Маршрут курьера заказа из dispatch (GET /v1/admin/orders/{id}/route).
 *
 * 404 — штатное «маршрута ещё нет» (курьер не назначен или dispatch ещё
 * не строил маршрут): route=null, error=null — карта показывает резервную
 * SVG-схему. Остальные ошибки (503, сеть) отдаются в error, но не ломают
 * карточку/карту — схема остаётся рабочей.
 */
export function useOrderRoute(
  orderId: number | null | undefined,
  enabled = true,
  reloadKey = 0,
): OrderRouteState {
  const [state, setState] = useState<OrderRouteState>({
    route: null,
    loading: false,
    error: null,
  });

  useEffect(() => {
    setState({ route: null, loading: false, error: null });
    if (!enabled || !orderId) return;

    const controller = new AbortController();
    let cancelled = false;
    setState({ route: null, loading: true, error: null });

    fetchOrderRoute(orderId, controller.signal)
      .then((route) => {
        if (cancelled) return;
        setState({ route, loading: false, error: null });
      })
      .catch((e: unknown) => {
        if (controller.signal.aborted || cancelled) return;
        if (e instanceof ApiError && e.status === 404) {
          setState({ route: null, loading: false, error: null });
          return;
        }
        setState({
          route: null,
          loading: false,
          error:
            e instanceof Error ? e.message : "Не удалось загрузить маршрут",
        });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [orderId, enabled, reloadKey]);

  return state;
}
