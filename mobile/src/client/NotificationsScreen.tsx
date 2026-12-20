import React, { useCallback, useRef, useState } from "react";
import { ActivityIndicator, AppState, Button, FlatList, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../App";
import { api, NotifySchemas } from "../shared/api";
import { colors } from "../shared/theme";
import { fmtDate, notificationTitle } from "../shared/domain";

type Props = NativeStackScreenProps<RootStackParamList, "Notifications">;
type Notification = NotifySchemas["NotificationOut"];

const PAGE = 30;
const REFRESH_MS = 30_000;

// Список уведомлений клиента: обновляется при открытии, по pull-to-refresh и раз в 30 с, пока экран открыт.
// Прочитанным уведомление становится, когда его открыли (тап), — отметка уходит на сервер.
export default function NotificationsScreen({ navigation }: Props) {
  const [items, setItems] = useState<Notification[]>([]);
  const itemsRef = useRef<Notification[]>([]);
  itemsRef.current = items;
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);

  // silent — фоновое обновление: ошибка не затирает уже показанный список
  const loadFirst = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const r = await api.notifications({ limit: PAGE });
      // свежая первая страница + уже подгруженные более старые записи
      const oldest = r.items.length ? Math.min(...r.items.map((n) => n.id)) : Infinity;
      setItems([...r.items, ...itemsRef.current.filter((n) => n.id < oldest)]);
      if (!silent) setHasMore(r.items.length === PAGE);
      setError(null);
    } catch (e) {
      if (!silent || itemsRef.current.length === 0) {
        setError(e instanceof Error ? e.message : "Не удалось загрузить уведомления");
      }
    } finally {
      setLoading(false);
    }
  }, []);

  const loadMore = async () => {
    const last = items[items.length - 1];
    if (!last || loadingMore) return;
    setLoadingMore(true);
    try {
      const r = await api.notifications({ limit: PAGE, beforeId: last.id });
      setItems((prev) => [...prev, ...r.items.filter((n) => !prev.some((p) => p.id === n.id))]);
      setHasMore(r.items.length === PAGE);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось загрузить ещё");
    } finally {
      setLoadingMore(false);
    }
  };

  // Тап: отметить прочитанным (сразу в UI, запрос не блокирует переход) и открыть карточку заказа
  const open = (n: Notification) => {
    if (!n.is_read) {
      setItems((prev) => prev.map((x) => (x.id === n.id ? { ...x, is_read: true } : x)));
      void api.markNotificationRead(n.id).catch(() => {}); // не смогли отметить — покажем как непрочитанное при следующей загрузке
    }
    navigation.navigate("Order", { id: n.order_id });
  };

  // При открытии и каждые 30 с, пока экран в фокусе и приложение активно
  useFocusEffect(
    useCallback(() => {
      void loadFirst();
      const timer = setInterval(() => {
        if (AppState.currentState === "active") void loadFirst(true);
      }, REFRESH_MS);
      return () => clearInterval(timer);
    }, [loadFirst]),
  );

  if (loading && items.length === 0) return <ActivityIndicator style={{ marginTop: 40 }} />;
  if (error && items.length === 0) {
    return (
      <View style={s.center}>
        <Text>{error}</Text>
        <Button color={colors.text} title="Повторить" onPress={() => void loadFirst()} />
      </View>
    );
  }

  return (
    <FlatList
      data={items}
      keyExtractor={(n) => String(n.id)}
      refreshing={loading}
      onRefresh={() => void loadFirst()}
      ListHeaderComponent={error ? <Text style={s.banner}>{error}</Text> : undefined}
      ListEmptyComponent={<Text style={s.empty}>Уведомлений нет</Text>}
      ListFooterComponent={
        hasMore ? (
          <View style={s.more}>
            {loadingMore ? <ActivityIndicator /> : <Button color={colors.text} title="Показать ещё" onPress={() => void loadMore()} />}
          </View>
        ) : undefined
      }
      renderItem={({ item }) => {
        const unread = !item.is_read;
        return (
          <TouchableOpacity style={s.item} activeOpacity={0.7} onPress={() => open(item)}>
            <View style={[s.dot, !unread && s.dotOff]} />
            <View style={s.body}>
              <Text style={[s.title, unread && s.bold]}>{notificationTitle(item.type)}</Text>
              <Text>{item.text}</Text>
              <Text style={s.time}>{fmtDate(item.created_at)} · заказ №{item.order_id}</Text>
            </View>
          </TouchableOpacity>
        );
      }}
    />
  );
}

const s = StyleSheet.create({
  center: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24, gap: 12 },
  empty: { textAlign: "center", marginTop: 40, color: colors.textMuted },
  banner: { padding: 12, color: colors.text, fontWeight: "700" },
  more: { padding: 16 },
  item: { flexDirection: "row", gap: 12, padding: 16, borderBottomWidth: 1, borderColor: colors.line },
  dot: { width: 10, height: 10, borderRadius: 5, backgroundColor: colors.text, marginTop: 6 },
  dotOff: { backgroundColor: "transparent" },
  body: { flex: 1, gap: 2 },
  title: { fontSize: 16 },
  bold: { fontWeight: "700" },
  time: { color: colors.textFaint, fontSize: 12 },
});
