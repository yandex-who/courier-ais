import React from "react";
import { StyleSheet, View } from "react-native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../App";
import { api } from "../shared/api";
import BigButton from "../shared/components/BigButton";
import OrdersListView from "../shared/components/OrdersListView";
import { Row, toRow } from "../shared/domain";
import { useHeader } from "../shared/useHeader";

type Props = NativeStackScreenProps<RootStackParamList, "Orders">;

const load = async (): Promise<Row[]> => (await api.orders()).items.map(toRow);

// M14 «Мобильное приложение: режим клиента» — список заказов клиента и создание заказа
export default function OrdersScreen({ navigation }: Props) {
  useHeader(navigation, "Мои заказы");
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
  bar: { padding: 12, gap: 8, borderTopWidth: 1, borderColor: "#ddd" },
});
