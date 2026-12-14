import React, { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, Linking, ScrollView, StyleSheet, Text, View } from "react-native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../App";
import { api, Schemas } from "../shared/api";
import { ApiError } from "../shared/api/client";
import BigButton from "../shared/components/BigButton";
import InfoRow from "../shared/components/InfoRow";
import ReasonModal from "../shared/components/ReasonModal";
import { FINAL_STATUSES, NEXT_STATUS, STATUS_LABEL } from "../shared/domain";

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

  // В API курьера нет запроса одного заказа — берём его из списка назначенных
  const load = useCallback(async () => {
    setLoadError(null);
    try {
      const { items } = await api.courierOrders();
      const found = items.find((o) => o.id === id);
      if (!found) throw new Error("Заказ больше не назначен вам");
      setOrder(found);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : "Не удалось загрузить заказ");
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  // Ошибка действия: 409 — заказ изменился, обновляем карточку и «успех» не показываем
  const fail = async (e: unknown, fallback: string) => {
    setActionError(e instanceof Error ? e.message : fallback);
    if (e instanceof ApiError && e.status === 409) await load();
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
    try {
      await api.refuseOrder(order.id, reason);
      setRefusing(false);
      navigation.goBack(); // список перезагрузится при возврате
    } catch (e) {
      setRefusing(false);
      await fail(e, "Не удалось отказаться от заказа");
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
  if (!order) return <ActivityIndicator style={{ marginTop: 40 }} />;

  const finished = FINAL_STATUSES.includes(order.status);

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
        onPress={() => void Linking.openURL(`tel:${order.recipient_phone}`)}
      />

      {actionError ? <Text style={s.error}>{actionError}</Text> : null}

      {finished ? (
        <Text style={s.done}>Заказ завершён</Text>
      ) : (
        <>
          {next ? <BigButton title={`Отметить: ${STATUS_LABEL[next]}`} loading={busy} onPress={() => void advance()} /> : null}
          {order.status === "assigned" ? (
            <BigButton title="Отказаться от заказа" kind="danger" disabled={busy} onPress={() => setRefusing(true)} />
          ) : null}
        </>
      )}

      <ReasonModal
        visible={refusing}
        title="Отказ от заказа"
        confirmLabel="Отказаться"
        busy={busy}
        onConfirm={(reason) => void refuse(reason)}
        onCancel={() => setRefusing(false)}
      />
    </ScrollView>
  );
}

const s = StyleSheet.create({
  container: { padding: 16, gap: 14 },
  center: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24, gap: 12 },
  title: { fontSize: 22, fontWeight: "700" },
  error: { color: "crimson", fontSize: 16 },
  done: { fontSize: 16, color: "#666" },
});
