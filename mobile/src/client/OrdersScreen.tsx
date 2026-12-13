import React from "react";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../App";
import { api } from "../shared/api";
import OrdersListView from "../shared/components/OrdersListView";
import { Row, toRow } from "../shared/domain";
import { useHeader } from "../shared/useHeader";

type Props = NativeStackScreenProps<RootStackParamList, "Orders">;

const load = async (): Promise<Row[]> => (await api.orders()).items.map(toRow);

// M14 «Мобильное приложение: режим клиента» — список заказов клиента
export default function OrdersScreen({ navigation }: Props) {
  useHeader(navigation, "Мои заказы");
  return <OrdersListView load={load} onOpen={(id) => navigation.navigate("Order", { id })} />;
}
