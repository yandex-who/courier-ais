import React, { useCallback, useRef, useState } from "react";
import { ActivityIndicator, Button, ScrollView, StyleSheet, Text, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../../App";
import { api, Schemas } from "../api";
import { ApiError } from "../api/client";
import BigButton from "../components/BigButton";
import InfoRow from "../components/InfoRow";
import OrderMap from "../components/OrderMap";
import ReasonModal from "../components/ReasonModal";
import { CHANGEABLE_STATUSES, FINAL_STATUSES, fmtDate, fmtRub, STATUS_LABEL } from "../domain";
import { routeSummary } from "../route";
import { useOrderPosition } from "../tracking/useOrderPosition";
import { useOrderRoute } from "../tracking/useOrderRoute";
import { colors } from "../theme";

type Props = NativeStackScreenProps<RootStackParamList, "Order">;

const addr = (a: Schemas["Address"]) => (a.extra ? `${a.text} (${a.extra})` : a.text);

function parcelText(p: Schemas["Parcel"]) {
  const parts = [`${p.weight_kg} кг`];
  if (p.size) parts.push(`размер ${p.size}`);
  if (p.length_cm && p.width_cm && p.height_cm) parts.push(`${p.length_cm}×${p.width_cm}×${p.height_cm} см`);
  if (p.fragile) parts.push("хрупкое");
  return parts.join(", ");
}

export default function OrderScreen({ navigation, route }: Props) {
  const { id } = route.params;
  const [order, setOrder] = useState<Schemas["OrderResponse"] | null>(null);
  const orderRef = useRef<Schemas["OrderResponse"] | null>(null);
  orderRef.current = order;
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Трек курьера по WebSocket: подключаемся, пока заказ не завершён; на «Доставлен»/«Отменён»
  // хук закрывает соединение (и сервер тоже присылает 1000)
  const trackEnabled = !!order && !FINAL_STATUSES.includes(order.status);
  const { position, status: trackStatus } = useOrderPosition(id, trackEnabled);
  // Маршрут перезапрашиваем при смене курьера/статуса: dispatch пересчитывает его на событиях заказа
  const { route: orderRoute, error: routeError } = useOrderRoute(
    id,
    !!order,
    `${order?.courier_id ?? ""}:${order?.status ?? ""}`,
  );
  const trackText =
    trackStatus === "live"
      ? `Курьер на карте · обновлено ${position ? new Date(position.recordedAt).toLocaleTimeString("ru-RU") : ""}`
      : trackStatus === "connecting"
        ? "Ищем курьера…"
        : trackStatus === "waiting"
          ? "Курьер ещё не прислал позицию"
          : trackStatus === "unavailable"
            ? "Трек временно недоступен, переподключаемся…"
            : trackStatus === "unauthorized"
              ? "Нет доступа к треку: войдите снова"
              : null;

  // Возвращает true, если карточку удалось обновить. Если она уже показана, ошибка сети экран не затирает.
  const load = useCallback(async (): Promise<boolean> => {
    try {
      setOrder(await api.order(id));
      setError(null);
      return true;
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) {
        setOrder(null);
        setError(e.message);
      } else if (!orderRef.current) {
        setError(e instanceof Error ? e.message : "Не удалось загрузить заказ");
      }
      return false;
    }
  }, [id]);

  // Грузим при открытии и при возврате (например, после изменения заказа в форме)
  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  const cancel = async (reason: string) => {
    if (!order || busy) return;
    setBusy(true);
    setActionError(null);
    setCancelError(null);
    try {
      setOrder(await api.cancelOrder(order.id, reason));
      setCancelling(false);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        // курьер уже забрал заказ: закрываем диалог, обновляем карточку (кнопки исчезнут)
        setCancelling(false);
        const message = "Курьер уже забрал заказ, отменить его больше нельзя";
        const refreshed = await load();
        setActionError(refreshed ? message : `${message}. Не удалось обновить карточку, проверьте связь`);
      } else {
        // остальные ошибки показываем в диалоге: причина остаётся, можно повторить
        setCancelError(e instanceof Error ? e.message : "Не удалось отменить заказ");
      }
    } finally {
      setBusy(false);
    }
  };

  if (error) {
    return (
      <View style={s.center}>
        <Text>{error}</Text>
        <Button color={colors.text} title="Повторить" onPress={() => void load()} />
      </View>
    );
  }
  if (!order) return <ActivityIndicator color={colors.text} style={{ marginTop: 40 }} />;

  const canChange = CHANGEABLE_STATUSES.includes(order.status); // после «Забран» кнопок нет вообще

  return (
    <>
      <ScrollView contentContainerStyle={s.container}>
        <Text style={s.title}>Заказ №{order.id}</Text>
        <InfoRow label="Статус" value={STATUS_LABEL[order.status]} />
        <InfoRow label="Стоимость" value={fmtRub(order.price_rub)} />
        <InfoRow label="Забрать" value={addr(order.pickup)} />
        <InfoRow label="Доставить" value={addr(order.dropoff)} />
        <InfoRow label="Получатель" value={`${order.recipient.name}, ${order.recipient.phone}`} />
        <InfoRow label="Посылка" value={parcelText(order.parcel)} />
        {order.comment ? <InfoRow label="Комментарий" value={order.comment} /> : null}
        {order.expected_at ? <InfoRow label="Ожидаемое время доставки" value={fmtDate(order.expected_at)} /> : null}
        <InfoRow label="Создан" value={fmtDate(order.created_at)} />

        <OrderMap pickup={order.pickup} dropoff={order.dropoff} courier={position} route={orderRoute} />
        {orderRoute ? <Text style={s.route}>{routeSummary(orderRoute)}</Text> : null}
        {routeError ? <Text style={s.track}>{routeError}</Text> : null}
        {trackText ? <Text style={s.track}>{trackText}</Text> : null}

        {actionError ? <Text style={s.error}>{actionError}</Text> : null}
        {canChange ? (
          <View style={s.actions}>
            <BigButton title="Изменить" kind="secondary" onPress={() => navigation.navigate("OrderForm", { id: order.id })} />
            <BigButton
              title="Отменить заказ"
              kind="danger"
              onPress={() => {
                setCancelError(null);
                setCancelling(true);
              }}
            />
          </View>
        ) : null}
      </ScrollView>

      <ReasonModal
        visible={cancelling}
        title="Отменить заказ?"
        confirmLabel="Отменить заказ"
        busy={busy}
        error={cancelError}
        onConfirm={(reason) => void cancel(reason)}
        onCancel={() => {
          setCancelling(false);
          setCancelError(null);
        }}
      />
    </>
  );
}

const s = StyleSheet.create({
  container: { padding: 16, gap: 12 },
  center: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24, gap: 12 },
  title: { fontSize: 20, fontWeight: "700" },
  actions: { gap: 12, marginTop: 8 },
  error: { color: colors.text, fontWeight: "600" },
  track: { color: colors.textMuted, fontSize: 13 },
  route: { color: colors.text, fontSize: 13, fontWeight: "600" },
});
