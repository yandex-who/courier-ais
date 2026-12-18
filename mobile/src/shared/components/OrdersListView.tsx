import React, { useCallback, useRef, useState } from "react";
import { useFocusEffect } from "@react-navigation/native";
import { ActivityIndicator, Button, SectionList, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { FINAL_STATUSES, Row, STATUS_LABEL } from "../domain";

type Props = {
  /** Должна быть стабильной (объявлена вне компонента): от неё зависит перезагрузка */
  load: () => Promise<Row[]>;
  onOpen: (id: number) => void;
  /** Вызывается после каждой успешной загрузки (например, для счётчика) */
  onLoaded?: (rows: Row[]) => void;
};

/** Список «Активные / История» с загрузкой, ошибкой и pull-to-refresh. Общий для клиента и курьера. */
export default function OrdersListView({ load, onOpen, onLoaded }: Props) {
  const onLoadedRef = useRef(onLoaded);
  onLoadedRef.current = onLoaded;
  const [rows, setRows] = useState<Row[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const loaded = await load();
      setRows(loaded);
      onLoadedRef.current?.(loaded);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось загрузить заказы");
    } finally {
      setLoading(false);
    }
  }, [load]);

  // Загружаем при открытии и при возврате на экран (например, после смены статуса в карточке)
  useFocusEffect(
    useCallback(() => {
      void reload();
    }, [reload]),
  );

  if (loading && rows.length === 0) return <ActivityIndicator style={{ marginTop: 40 }} />;
  if (error) {
    return (
      <View style={s.center}>
        <Text>{error}</Text>
        <Button title="Повторить" onPress={() => void reload()} />
      </View>
    );
  }

  const sections = [
    { title: "Активные", data: rows.filter((o) => !FINAL_STATUSES.includes(o.status)) },
    { title: "История", data: rows.filter((o) => FINAL_STATUSES.includes(o.status)) },
  ].filter((x) => x.data.length > 0);

  return (
    <SectionList
      sections={sections}
      keyExtractor={(o) => String(o.id)}
      refreshing={loading}
      onRefresh={() => void reload()}
      ListEmptyComponent={<Text style={s.center}>Заказов нет</Text>}
      renderSectionHeader={({ section }) => <Text style={s.section}>{section.title}</Text>}
      renderItem={({ item }) => (
        <TouchableOpacity style={s.card} onPress={() => onOpen(item.id)}>
          <Text style={s.title}>Заказ №{item.id}</Text>
          {item.pickup ? <Text>Забрать: {item.pickup}</Text> : null}
          <Text>{item.pickup ? `Доставить: ${item.address}` : item.address}</Text>
          <Text>Получатель: {item.recipient}</Text>
          <Text style={s.status}>{STATUS_LABEL[item.status]}</Text>
        </TouchableOpacity>
      )}
    />
  );
}

const s = StyleSheet.create({
  center: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24, gap: 12 },
  section: { padding: 8, paddingLeft: 16, backgroundColor: "#f3f3f3", fontWeight: "600" },
  card: { padding: 16, borderBottomWidth: 1, borderColor: "#eee", gap: 4 },
  title: { fontWeight: "600", fontSize: 16 },
  status: { color: "#666" },
});
