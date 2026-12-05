import React, { useCallback, useEffect, useState } from "react";
import { SectionList, Text, TouchableOpacity, StyleSheet, ActivityIndicator, View } from "react-native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../App";
import { getOrders } from "../api";
import { useAuth } from "../auth";
import { FINAL_STATUSES, Order } from "../types";

type Props = NativeStackScreenProps<RootStackParamList, "Orders">;

export default function OrdersScreen({ navigation }: Props) {
  const { token, role, signOut } = useAuth();
  const [orders, setOrders] = useState<Order[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setOrders(await getOrders(token!));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось загрузить заказы");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    navigation.setOptions({
      title: role === "courier" ? "Назначенные заказы" : "Мои заказы",
      headerRight: () => <Text onPress={signOut}>Выйти</Text>,
    });
  }, [navigation, role, signOut]);

  if (loading && orders.length === 0) return <ActivityIndicator style={{ marginTop: 40 }} />;
  if (error) return <View style={s.center}><Text>{error}</Text></View>;

  const sections = [
    { title: "Активные", data: orders.filter((o) => !FINAL_STATUSES.includes(o.status)) },
    { title: "История", data: orders.filter((o) => FINAL_STATUSES.includes(o.status)) },
  ].filter((x) => x.data.length > 0);

  return (
    <SectionList
      sections={sections}
      keyExtractor={(o) => String(o.id)}
      refreshing={loading}
      onRefresh={load}
      ListEmptyComponent={<Text style={s.center}>Заказов нет</Text>}
      renderSectionHeader={({ section }) => <Text style={s.section}>{section.title}</Text>}
      renderItem={({ item }) => (
        <TouchableOpacity style={s.card} onPress={() => navigation.navigate("Order", { id: item.id })}>
          <Text style={s.title}>Заказ №{item.id}</Text>
          <Text>{item.delivery.text}</Text>
          {role === "courier" && <Text>Получатель: {item.recipient.name}</Text>}
          <Text style={s.status}>{item.status}</Text>
        </TouchableOpacity>
      )}
    />
  );
}

const s = StyleSheet.create({
  center: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24 },
  section: { padding: 8, paddingLeft: 16, backgroundColor: "#f3f3f3", fontWeight: "600" },
  card: { padding: 16, borderBottomWidth: 1, borderColor: "#eee", gap: 4 },
  title: { fontWeight: "600", fontSize: 16 },
  status: { color: "#666" },
});