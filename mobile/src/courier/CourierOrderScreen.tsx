import React, { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, Linking, ScrollView, StyleSheet, Text, View } from "react-native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../App";
import { api, Schemas } from "../shared/api";
import { ApiError } from "../shared/api/client";
import BigButton from "../shared/components/BigButton";
import InfoRow from "../shared/components/InfoRow";
import OrderMap from "../shared/components/OrderMap";
import ReasonModal from "../shared/components/ReasonModal";
import { FINAL_STATUSES, NEXT_STATUS, STATUS_LABEL } from "../shared/domain";
import { routeSummary } from "../shared/route";
import { colors } from "../shared/theme";
import { useOrderPosition } from "../shared/tracking/useOrderPosition";
import { useOrderRoute } from "../shared/tracking/useOrderRoute";

type Props = NativeStackScreenProps<RootStackParamList, "CourierOrder">;
type Order = Schemas["CourierOrderResponse"];

// Карточка заказа курьера: адреса, получатель со звонком, одна главная кнопка следующего статуса
export default function CourierOrderScreen({ route, navigation }: Props) {
  const { id } = route.params;
  const [order, setOrder] = useState<Order | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [refusing, setRefusing] = useState(false);
  const [refuseError, setRefuseError] = useState<string | null>(null);

  // soft: после 409 неудачная перезагрузка (нет сети) не должна затирать текст ошибки действия
  const load = useCallback(
    async (soft = false): Promise<boolean> => {
      if (!soft) setLoadError(null);
      try {
        setOrder(await api.courierOrder(id));
        setLoadError(null);
        return true;
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) {
          // заказ снят с курьера или не его — окончательный ответ, показываем всегда
          setLoadError("Заказ больше не назначен вам");
          return true;
        }
        if (!soft) setLoadError(e instanceof Error ? e.message : "Не удалось загрузить заказ");
        return false;
      }
    },
    [id],
  );

  useEffect(() => {
    void load();
  }, [load]);

  const finished = !!order && FINAL_STATUSES.includes(order.status);
  // Маршрут из dispatch (общий на заказы курьера) и своя позиция для маркера K
  const { route: orderRoute, error: routeError } = useOrderRoute(
    id,
    !!order,
    `${order?.status ?? ""}`,
  );
  const { position } = useOrderPosition(id, !!order && !finished);

  // Ошибка действия: 409 — заказ изменился, обновляем карточку и «успех» не показываем
  const fail = async (e: unknown, fallback: string) => {
    const message = e instanceof Error ? e.message : fallback;
    setActionError(message);
    if (e instanceof ApiError && e.status === 409) {
      const refreshed = await load(true);
      if (!refreshed) setActionError(`${message}. Не удалось обновить карточку, проверьте связь`);
    }
  };

  // На устройстве без звонилки openURL отклоняется: ловим и подсказываем номер
  const call = async (phone: string) => {
    try {
      await Linking.openURL(`tel:${phone}`);
    } catch {
      setActionError(`Не удалось начать звонок. Номер получателя: ${phone}`);
    }
  };

  const next = order ? NEXT_STATUS[order.status] : undefined;

  const advance = async () => {
    if (!order || !next || busy) return;
    setBusy(true);
    setActionError(null);
    try {
      setOrder(await api.updateOrderStatus(order.id, next));
    } catch (e) {
      await fail(e, "Не удалось обновить статус");
    } finally {
      setBusy(false);
    }
  };

  const refuse = async (reason: string) => {
    if (!order || busy) return;
    setBusy(true);
    setActionError(null);
    setRefuseError(null);
    try {
      await api.refuseOrder(order.id, reason);
      setRefusing(false);
      navigation.goBack(); // список перезагрузится при возврате
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        // заказ изменился (например, уже забран): закрываем диалог и обновляем карточку
        setRefusing(false);
        await fail(e, "Не удалось отказаться от заказа");
      } else {
        // остальные ошибки показываем в диалоге: причина остаётся, можно повторить
        setRefuseError(e instanceof Error ? e.message : "Не удалось отказаться от заказа");
      }
    } finally {
      setBusy(false);
    }
  };

  if (loadError) {
    return (
      <View style={s.center}>
        <Text>{loadError}</Text>
        <BigButton title="Повторить" kind="secondary" onPress={() => void load()} />
      </View>
    );
  }
  if (!order) return <ActivityIndicator color={colors.text} style={{ marginTop: 40 }} />;

  return (
    <ScrollView contentContainerStyle={s.container}>
      <Text style={s.title}>Заказ №{order.id}</Text>
      <InfoRow label="Статус" value={STATUS_LABEL[order.status]} />
      <InfoRow label="Забрать" value={order.pickup_text} />
      <InfoRow label="Доставить" value={order.dropoff_text} />
      <InfoRow label="Получатель" value={`${order.recipient_name}, ${order.recipient_phone}`} />
      <BigButton
        title="Позвонить получателю"
        kind="secondary"
        onPress={() => void call(order.recipient_phone)}
      />

      <OrderMap
        pickup={{ lat: order.pickup_lat, lon: order.pickup_lon }}
        dropoff={{ lat: order.lat, lon: order.lon }}
        courier={position}
        route={orderRoute}
      />
      {orderRoute ? <Text style={s.route}>{routeSummary(orderRoute)}</Text> : null}
      {routeError ? <Text style={s.note}>{routeError}</Text> : null}

      {actionError ? <Text style={s.error}>{actionError}</Text> : null}

      {finished ? (
        <Text style={s.done}>Заказ завершён</Text>
      ) : (
        <>
          {next ? <BigButton title={`Отметить: ${STATUS_LABEL[next]}`} loading={busy} onPress={() => void advance()} /> : null}
          {order.status === "assigned" ? (
            <BigButton title="Отказаться от заказа" kind="danger" disabled={busy} onPress={() => {
                setRefuseError(null);
                setRefusing(true);
              }} />
          ) : null}
        </>
      )}

      <ReasonModal
        visible={refusing}
        title="Отказ от заказа"
        confirmLabel="Отказаться"
        busy={busy}
        error={refuseError}
        onConfirm={(reason) => void refuse(reason)}
        onCancel={() => {
          setRefusing(false);
          setRefuseError(null);
        }}
      />
    </ScrollView>
  );
}

const s = StyleSheet.create({
  container: { padding: 16, gap: 14 },
  center: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24, gap: 12 },
  title: { fontSize: 22, fontWeight: "700" },
  error: { color: colors.text, fontSize: 16, fontWeight: "700" },
  done: { fontSize: 16, color: colors.textMuted },
  route: { color: colors.text, fontSize: 13, fontWeight: "600" },
  note: { color: colors.textMuted, fontSize: 13 },
});
