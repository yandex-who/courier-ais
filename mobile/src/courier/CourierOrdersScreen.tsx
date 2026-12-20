import React, { useCallback, useEffect, useState } from "react";
import { StyleSheet, Text, View } from "react-native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../App";
import { api } from "../shared/api";
import BigButton from "../shared/components/BigButton";
import OrdersListView from "../shared/components/OrdersListView";
import { ApiError } from "../shared/api/client";
import { FINAL_STATUSES, Row, SHIFT_LABEL, ShiftStatus, toRow } from "../shared/domain";
import { useHeader } from "../shared/useHeader";
import { colors } from "../shared/theme";
import { useCourierTracking } from "./useCourierTracking";

type Props = NativeStackScreenProps<RootStackParamList, "Orders">;

const load = async (): Promise<Row[]> => (await api.courierOrders()).items.map(toRow);

// M15 «Мобильное приложение: режим курьера» — смена и назначенные заказы
export default function CourierOrdersScreen({ navigation }: Props) {
  useHeader(navigation, "Назначенные заказы");

  // Статус смены хранится на сервере: после перезахода в аккаунт подтягиваем его,
  // иначе экран всегда показывал бы «Не на смене» (смена при выходе не закрывается)
  const [shift, setShift] = useState<ShiftStatus>("off");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState<number | null>(null);

  useEffect(() => {
    api
      .getShift()
      .then((r) => {
        setShift(r.shift_status);
        setActive(r.active_orders);
      })
      .catch(() => {
        // экран не ломаем: останется «Не на смене», а сервер всё равно проверит действия
      });
  }, []);

  const onLoaded = useCallback((rows: Row[]) => {
    setActive(rows.filter((r) => !FINAL_STATUSES.includes(r.status)).length);
  }, []);

  const toggle = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      if (shift === "off") {
        const r = await api.startShift();
        setShift(r.shift_status ?? "free");
      } else {
        const r = await api.endShift();
        setShift(r.shift_status ?? "off");
        setActive(null);
      }
    } catch (e) {
      // 409 при завершении — сервер тоже не даёт закончить смену с активными заказами
      if (e instanceof ApiError && e.status === 409 && shift !== "off") {
        setError("Нельзя завершить смену: есть активные заказы");
      } else {
        setError(e instanceof Error ? e.message : "Не удалось сменить статус смены");
      }
    } finally {
      setBusy(false);
    }
  };

  const onShift = shift !== "off";
  // Пока список не загружен (active === null), кнопку не блокируем: решит сервер (409)
  const hasActive = onShift && active !== null && active > 0;

  // Геопозиция отправляется, пока курьер на смене и приложение открыто: без свежей точки
  // dispatch не может назначить заказ (проверено на реальном core). НЭ5 ограничивает
  // показ трека клиенту, а не передачу точки курьером.
  const tracking = useCourierTracking(onShift);
  const trackingText =
    tracking.permission === "denied"
      ? "Трекинг: нет доступа к геопозиции"
      : tracking.permission === "unknown"
        ? "Трекинг: запрос доступа к геопозиции…"
        : tracking.pending > 0
          ? `Трекинг активен · ждут отправки: ${tracking.pending}`
          : "Трекинг активен";

  return (
    <View style={s.root}>
      <View style={s.shift}>
        <Text style={s.status}>{SHIFT_LABEL[shift]}</Text>
        {onShift && active !== null ? <Text style={s.count}>Активных заказов: {active}</Text> : null}
        {onShift ? <Text style={s.tracking}>{trackingText}</Text> : null}
        {error ? <Text style={s.error}>{error}</Text> : null}
        {hasActive ? <Text style={s.hintSmall}>Завершить смену можно, когда не останется активных заказов</Text> : null}
        <BigButton
          title={onShift ? "Завершить смену" : "Начать смену"}
          kind={onShift ? "secondary" : "primary"}
          loading={busy}
          disabled={hasActive}
          onPress={() => void toggle()}
        />
      </View>

      {onShift ? (
        <OrdersListView load={load} onLoaded={onLoaded} onOpen={(id) => navigation.navigate("CourierOrder", { id })} />
      ) : (
        <View style={s.hint}>
          <Text style={s.hintText}>Вы не на смене. Начните смену, чтобы увидеть назначенные заказы.</Text>
        </View>
      )}
    </View>
  );
}

const s = StyleSheet.create({
  root: { flex: 1 },
  shift: { padding: 16, gap: 8, borderBottomWidth: 1, borderColor: colors.line },
  status: { fontSize: 22, fontWeight: "700" },
  count: { fontSize: 16, color: colors.textMuted },
  tracking: { fontSize: 13, color: colors.textFaint },
  error: { color: colors.text, fontWeight: "700" },
  hintSmall: { color: colors.textMuted },
  hint: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24 },
  hintText: { fontSize: 16, color: colors.textMuted, textAlign: "center" },
});
