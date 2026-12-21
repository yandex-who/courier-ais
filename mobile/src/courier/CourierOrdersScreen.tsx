import React, { useCallback, useState } from "react";
import { StyleSheet, Text, View } from "react-native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../App";
import { api } from "../shared/api";
import BigButton from "../shared/components/BigButton";
import OrdersListView from "../shared/components/OrdersListView";
import { FINAL_STATUSES, Row, SHIFT_LABEL, ShiftStatus, toRow } from "../shared/domain";
import { useHeader } from "../shared/useHeader";
import { colors } from "../shared/theme";

type Props = NativeStackScreenProps<RootStackParamList, "Orders">;

const load = async (): Promise<Row[]> => (await api.courierOrders()).items.map(toRow);

// M15 «Мобильное приложение: режим курьера» — смена и назначенные заказы.
// Репорт Макара: shift/end больше не блокируется активными заказами (409 ушёл) —
// free/busy при завершении уходят в ending («доездом») или off, а смена
// закрывается сама, когда довезён последний заказ.
export default function CourierOrdersScreen({ navigation }: Props) {
  useHeader(navigation, "Назначенные заказы");

  // В контракте нет запроса «текущий статус смены», поэтому до первого переключения считаем «Не на смене»
  const [shift, setShift] = useState<ShiftStatus>("off");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState<number | null>(null);

  const onLoaded = useCallback((rows: Row[]) => {
    setActive(rows.filter((r) => !FINAL_STATUSES.includes(r.status)).length);
  }, []);

  const toggle = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      if (shift === "off" || shift === "ending") {
        // off — выходим на смену; ending — передумал заканчивать (start из ending → free)
        const r = await api.startShift();
        setShift(r.shift_status ?? "free");
      } else {
        // free/busy: завершаем — сразу off (заказов нет) или ending «доездом»
        const r = await api.endShift();
        setShift(r.shift_status ?? "off");
        if ((r.shift_status ?? "off") === "off") setActive(null);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось сменить статус смены");
    } finally {
      setBusy(false);
    }
  };

  const onShift = shift !== "off";
  const isEnding = shift === "ending";

  return (
    <View style={s.root}>
      <View style={s.shift}>
        <Text style={s.status}>{SHIFT_LABEL[shift]}</Text>
        {onShift && active !== null ? <Text style={s.count}>Активных заказов: {active}</Text> : null}
        {error ? <Text style={s.error}>{error}</Text> : null}
        {isEnding && active ? (
          <Text style={s.hintSmall}>Новых заказов не будет. Смена закроется сама, когда довезёте активные заказы</Text>
        ) : null}
        <BigButton
          title={shift === "off" ? "Начать смену" : isEnding ? "Вернуться на смену" : "Завершить смену"}
          kind={onShift ? "secondary" : "primary"}
          loading={busy}
          onPress={() => void toggle()}
        />
      </View>

      {onShift ? (
        <OrdersListView load={load} onLoaded={onLoaded} onOpen={(id) => navigation.navigate("CourierOrder", { id })} />
      ) : (
        <View style={s.hint}>
          <Text style={s.hintText}>Вы не на смене. Начните смену, чтобы увидеть назначенные заказы.</Text>
        </View>
      )}
    </View>
  );
}

const s = StyleSheet.create({
  root: { flex: 1 },
  shift: { padding: 16, gap: 8, borderBottomWidth: 1, borderColor: colors.line },
  status: { fontSize: 22, fontWeight: "700" },
  count: { fontSize: 16, color: colors.textMuted },
  error: { color: colors.text, fontWeight: "700" },
  hintSmall: { color: colors.textMuted },
  hint: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24 },
  hintText: { fontSize: 16, color: colors.textMuted, textAlign: "center" },
});
