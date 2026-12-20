import React, { useCallback, useState } from "react";
import { StyleSheet, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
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
  useHeader(navigation, "Мои заказы");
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

  return (
    <View style={s.root}>
      <View style={s.list}>
        <OrdersListView load={load} onOpen={(id) => navigation.navigate("Order", { id })} />
      </View>
      <View style={s.bar}>
        <BigButton title="Новый заказ" onPress={() => navigation.navigate("OrderForm")} />
        <BigButton
          title={unread > 0 ? `Уведомления (${unread})` : "Уведомления"}
          kind="secondary"
          onPress={() => navigation.navigate("Notifications")}
        />
      </View>
    </View>
  );
}

const s = StyleSheet.create({
  root: { flex: 1 },
  list: { flex: 1 },
  bar: { padding: 12, gap: 8, borderTopWidth: 1, borderColor: colors.line },
});
