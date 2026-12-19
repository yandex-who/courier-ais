import React, { useCallback, useRef, useState } from "react";
import { useFocusEffect } from "@react-navigation/native";
import { ActivityIndicator, Button, SectionList, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { FINAL_STATUSES, Row, STATUS_LABEL } from "../domain";
import { colors } from "../theme";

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

  if (loading && rows.length === 0) return <ActivityIndicator color={colors.text} style={{ marginTop: 40 }} />;
  if (error) {
    return (
      <View style={s.center}>
        <Text>{error}</Text>
        <Button color={colors.text} title="Повторить" onPress={() => void reload()} />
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
      contentContainerStyle={{ paddingBottom: 24 }}
      renderSectionHeader={({ section }) => <Text style={s.section}>{section.title}</Text>}
      renderItem={({ item }) => {
        const done = FINAL_STATUSES.includes(item.status);
        return (
          <TouchableOpacity style={[s.card, done && s.cardDone]} activeOpacity={0.7} onPress={() => onOpen(item.id)}>
            <View style={s.head}>
              <Text style={s.title}>Заказ №{item.id}</Text>
              <Text style={[s.pill, done ? s.pillDone : s.pillActive]}>{STATUS_LABEL[item.status]}</Text>
            </View>
            <View style={s.route}>
              {item.pickup ? <View style={s.routeLine} /> : null}
              {item.pickup ? (
                <View style={s.stop}>
                  <View style={s.dot} />
                  <View style={s.stopText}>
                    <Text style={s.stopLabel}>Забрать</Text>
                    <Text style={s.address}>{item.pickup}</Text>
                  </View>
                </View>
              ) : null}
              <View style={s.stop}>
                <View style={s.ring} />
                <View style={s.stopText}>
                  <Text style={s.stopLabel}>Доставить</Text>
                  <Text style={s.address}>{item.address}</Text>
                </View>
              </View>
            </View>
            <Text style={s.recipient}>Получатель: {item.recipient}</Text>
          </TouchableOpacity>
        );
      }}
    />
  );
}

const s = StyleSheet.create({
  center: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24, gap: 12 },
  section: {
    paddingHorizontal: 16,
    paddingTop: 20,
    paddingBottom: 8,
    backgroundColor: colors.bg,
    color: colors.textMuted,
    fontSize: 12,
    fontWeight: "700",
    letterSpacing: 1,
    textTransform: "uppercase",
  },
  card: {
    marginHorizontal: 16,
    marginBottom: 12,
    padding: 16,
    borderWidth: 1.5,
    borderColor: colors.border,
    borderRadius: 16,
    backgroundColor: colors.bg,
    gap: 14,
  },
  cardDone: { borderColor: colors.line },
  head: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  title: { fontWeight: "700", fontSize: 18 },
  pill: { fontSize: 12, fontWeight: "700", paddingHorizontal: 10, paddingVertical: 4, borderRadius: 999, overflow: "hidden" },
  pillActive: { backgroundColor: colors.text, color: colors.bg },
  pillDone: { borderWidth: 1, borderColor: colors.textFaint, color: colors.textMuted },
  route: { gap: 12 },
  routeLine: { position: "absolute", left: 5, top: 10, bottom: 14, width: 2, backgroundColor: colors.line },
  stop: { flexDirection: "row", gap: 12, alignItems: "flex-start" },
  dot: { width: 12, height: 12, borderRadius: 6, backgroundColor: colors.text, marginTop: 4 },
  ring: { width: 12, height: 12, borderRadius: 6, borderWidth: 2, borderColor: colors.text, backgroundColor: colors.bg, marginTop: 4 },
  stopText: { flex: 1 },
  stopLabel: { fontSize: 11, fontWeight: "700", letterSpacing: 0.8, textTransform: "uppercase", color: colors.textFaint },
  address: { fontSize: 15 },
  recipient: { color: colors.textMuted, fontSize: 14 },
});
