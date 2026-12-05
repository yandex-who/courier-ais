import React, { useEffect, useState } from "react";
import { View, Text, StyleSheet, ActivityIndicator, ScrollView } from "react-native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../App";
import { getOrder } from "../api";
import { useAuth } from "../auth";
import { Address, Order } from "../types";

type Props = NativeStackScreenProps<RootStackParamList, "Order">;

const fmt = (iso?: string) => (iso ? new Date(iso).toLocaleString("ru-RU") : "");
const addr = (a: Address) => (a.details ? `${a.text} (${a.details})` : a.text);

export default function OrderScreen({ route }: Props) {
  const { token, role } = useAuth();
  const [order, setOrder] = useState<Order | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getOrder(token!, route.params.id)
      .then(setOrder)
      .catch((e) => setError(e instanceof Error ? e.message : "Ошибка"));
  }, [token, route.params.id]);

  if (error) return <View style={s.container}><Text>{error}</Text></View>;
  if (!order) return <ActivityIndicator style={{ marginTop: 40 }} />;

  const p = order.parcel;
  const parcel = `${p.size}, ${p.weight} кг${p.fragile ? ", хрупкое" : ""}${p.description ? `. ${p.description}` : ""}`;

  return (
    <ScrollView contentContainerStyle={s.container}>
      <Text style={s.title}>Заказ №{order.id}</Text>
      <Row label="Статус" value={order.status} />
      <Row label="Забрать" value={addr(order.pickup)} />
      <Row label="Доставить" value={addr(order.delivery)} />
      <Row label="Получатель" value={`${order.recipient.name}, ${order.recipient.phone}`} />
      <Row label="Посылка" value={parcel} />
      {role === "client" && <Row label="Стоимость" value={`${order.cost} ₽`} />}
      {role === "client" && order.expectedAt && (
        <Row label="Ожидаемое время доставки" value={fmt(order.expectedAt)} />
      )}
      {order.deliveredAt && <Row label="Доставлен" value={fmt(order.deliveredAt)} />}
      {order.cancelReason && <Row label="Причина отмены" value={order.cancelReason} />}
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
  title: { fontSize: 20, fontWeight: "700" },
  row: { gap: 2 },
  label: { color: "#888", fontSize: 12 },
});