import React, { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, Button, ScrollView, StyleSheet, Text, View } from "react-native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../../App";
import { api, Schemas } from "../api";
import { fmtDate, STATUS_LABEL } from "../domain";

type Props = NativeStackScreenProps<RootStackParamList, "Order">;
type Order = Schemas["OrderResponse"];

const addr = (a: Schemas["Address"]) => (a.extra ? `${a.text} (${a.extra})` : a.text);

function parcelText(p: Schemas["Parcel"]) {
  const parts = [`${p.weight_kg} кг`];
  if (p.length_cm && p.width_cm && p.height_cm) parts.push(`${p.length_cm}×${p.width_cm}×${p.height_cm} см`);
  if (p.fragile) parts.push("хрупкое");
  return parts.join(", ");
}

export default function OrderScreen({ route }: Props) {
  const { id } = route.params;
  const [order, setOrder] = useState<Order | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setOrder(await api.order(id));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось загрузить заказ");
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  if (error) {
    return (
      <View style={s.center}>
        <Text>{error}</Text>
        <Button title="Повторить" onPress={() => void load()} />
      </View>
    );
  }
  if (!order) return <ActivityIndicator style={{ marginTop: 40 }} />;

  return (
    <ScrollView contentContainerStyle={s.container}>
      <Text style={s.title}>Заказ №{order.id}</Text>
      <Row label="Статус" value={STATUS_LABEL[order.status]} />
      <Row label="Забрать" value={addr(order.pickup)} />
      <Row label="Доставить" value={addr(order.dropoff)} />
      <Row label="Получатель" value={`${order.recipient.name}, ${order.recipient.phone}`} />
      <Row label="Посылка" value={parcelText(order.parcel)} />
      {order.comment ? <Row label="Комментарий" value={order.comment} /> : null}
      {order.expected_at ? <Row label="Ожидаемое время доставки" value={fmtDate(order.expected_at)} /> : null}
      <Row label="Создан" value={fmtDate(order.created_at)} />
    </ScrollView>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <View style={s.row}>
      <Text style={s.label}>{label}</Text>
      <Text>{value}</Text>
    </View>
  );
}

const s = StyleSheet.create({
  container: { padding: 16, gap: 12 },
  center: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24, gap: 12 },
  title: { fontSize: 20, fontWeight: "700" },
  row: { gap: 2 },
  label: { color: "#888", fontSize: 12 },
});
