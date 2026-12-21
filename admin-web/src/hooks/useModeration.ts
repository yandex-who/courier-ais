import { useCallback, useEffect, useState } from "react";
import { fetchPendingCouriers, fetchPendingPartners } from "../api/admin";
import type { PendingCourier, PendingPartner } from "../api/types";

type ListState<T> = {
  items: T[];
  loading: boolean;
  error: string | null;
  reload: () => void;
};

function usePendingList<T>(
  fetcher: (signal?: AbortSignal) => Promise<{ items: T[]; total: number }>,
): ListState<T> {
  const [items, setItems] = useState<T[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const reload = useCallback(() => setReloadKey((k) => k + 1), []);

  // Возвращаясь в окно из мобильного приложения/другой вкладки, подтягиваем
  // свежие заявки: иначе список остаётся таким, каким был при открытии страницы.
  useEffect(() => {
    const onFocus = () => reload();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [reload]);

  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    setLoading(true);
    setError(null);

    fetcher(controller.signal)
      .then((res) => {
        if (!cancelled) setItems(res.items);
      })
      .catch((e: unknown) => {
        if (controller.signal.aborted) return;
        if (cancelled) return;
        setError(e instanceof Error ? e.message : "Не удалось загрузить список");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [fetcher, reloadKey]);

  return { items, loading, error, reload };
}

export function usePendingCouriers(): ListState<PendingCourier> {
  return usePendingList(fetchPendingCouriers);
}

export function usePendingPartners(): ListState<PendingPartner> {
  return usePendingList(fetchPendingPartners);
}
