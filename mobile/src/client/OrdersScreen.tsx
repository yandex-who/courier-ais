import React, { useCallback, useMemo, useState } from "react";
import { StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { Ionicons } from "@expo/vector-icons";
import { RootStackParamList } from "../../App";
import { api } from "../shared/api";
import BigButton from "../shared/components/BigButton";
import OrdersListView from "../shared/components/OrdersListView";
import { Row, toRow } from "../shared/domain";
import { colors } from "../shared/theme";
import { useHeader } from "../shared/useHeader";

type Props = NativeStackScreenProps<RootStackParamList, "Orders">;

const load = async (): Promise<Row[]> => (await api.orders()).items.map(toRow);

// M14 «Мобильное приложение: режим клиента» — список заказов клиента, создание заказа, уведомления
export default function OrdersScreen({ navigation }: Props) {
  const [unread, setUnread] = useState(0);

  // Счётчик непрочитанных: при открытии и возврате на экран; недоступность notify экран не ломает
  useFocusEffect(
    useCallback(() => {
      api
        .notifications({ limit: 1 })
        .then((r) => setUnread(r.unread_count))
        .catch(() => setUnread(0));
    }, []),
  );

  // Колокольчик с счётчиком непрочитанных в шапке экрана
  const bell = useMemo(
    () => (
      <TouchableOpacity onPress={() => navigation.navigate("Notifications")} style={s.bell} accessibilityLabel="Уведомления">
        <Ionicons name="notifications-outline" size={22} color={colors.text} />
        {unread > 0 ? (
          <View style={s.badge}>
            <Text style={s.badgeText}>{unread > 9 ? "9+" : unread}</Text>
          </View>
        ) : null}
      </TouchableOpacity>
    ),
    [navigation, unread],
  );

  useHeader(navigation, "Мои заказы", bell);

  return (
    <View style={s.root}>
      <View style={s.list}>
        <OrdersListView load={load} onOpen={(id) => navigation.navigate("Order", { id })} />
      </View>
      <View style={s.bar}>
        <BigButton title="Новый заказ" onPress={() => navigation.navigate("OrderForm")} />
      </View>
    </View>
  );
}

const s = StyleSheet.create({
  root: { flex: 1 },
  list: { flex: 1 },
  bar: { padding: 12, gap: 8, borderTopWidth: 1, borderColor: colors.line },
  bell: { padding: 4, paddingRight: 10 },
  badge: {
    position: "absolute",
    top: 0,
    right: 0,
    minWidth: 16,
    height: 16,
    borderRadius: 8,
    paddingHorizontal: 3,
    backgroundColor: colors.text,
    alignItems: "center",
    justifyContent: "center",
  },
  badgeText: { color: colors.bg, fontSize: 10, fontWeight: "700" },
});
