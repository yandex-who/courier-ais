import React from "react";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../App";
import { api } from "../shared/api";
import OrdersListView from "../shared/components/OrdersListView";
import { Row, toRow } from "../shared/domain";
import { useHeader } from "../shared/useHeader";

type Props = NativeStackScreenProps<RootStackParamList, "Orders">;

const load = async (): Promise<Row[]> => (await api.courierOrders()).items.map(toRow);

// M15 «Мобильное приложение: режим курьера» — назначенные заказы
export default function CourierOrdersScreen({ navigation }: Props) {
  useHeader(navigation, "Назначенные заказы");
  return <OrdersListView load={load} onOpen={(id) => navigation.navigate("Order", { id })} />;
}
