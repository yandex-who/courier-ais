import React, { useCallback, useRef, useState } from "react";
import { ActivityIndicator, AppState, Button, FlatList, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../App";
import { api } from "../shared/api";
import type { NotificationOut } from "../shared/api/types";
import { fmtDate, notificationTitle } from "../shared/domain";

type Props = NativeStackScreenProps<RootStackParamList, "Notifications">;

const PAGE = 30;
const REFRESH_MS = 30_000;

// Список уведомлений клиента: обновляется при открытии, по pull-to-refresh и раз в 30 с, пока экран открыт.
// Все уведомления отмечаются прочитанными при открытии; непрочитанные остаются выделенными, пока экран открыт.
export default function NotificationsScreen({ navigation }: Props) {
  const [items, setItems] = useState<NotificationOut[]>([]);
  const itemsRef = useRef<NotificationOut[]>([]);
  itemsRef.current = items;
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const wasUnread = useRef(new Set<number>());

  // silent — фоновое обновление: ошибка не затирает уже показанный список
  const loadFirst = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const r = await api.notifications({ limit: PAGE });
      r.items.forEach((n) => {
        if (!n.is_read) wasUnread.current.add(n.id);
      });
      // свежая первая страница + уже подгруженные более старые записи
      const oldest = r.items.length ? Math.min(...r.items.map((n) => n.id)) : Infinity;
      setItems([...r.items, ...itemsRef.current.filter((n) => n.id < oldest)]);
      if (!silent) setHasMore(r.items.length === PAGE);
      setError(null);
      if (r.unread_count > 0) void api.markAllNotificationsRead().catch(() => {}); // отметка о прочтении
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
        <Button title="Повторить" onPress={() => void loadFirst()} />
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
            {loadingMore ? <ActivityIndicator /> : <Button title="Показать ещё" onPress={() => void loadMore()} />}
          </View>
        ) : undefined
      }
      renderItem={({ item }) => {
        const fresh = wasUnread.current.has(item.id);
        return (
          <TouchableOpacity style={s.item} activeOpacity={0.7} onPress={() => navigation.navigate("Order", { id: item.order_id })}>
            <View style={[s.dot, !fresh && s.dotOff]} />
            <View style={s.body}>
              <Text style={[s.title, fresh && s.bold]}>{notificationTitle(item.type)}</Text>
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
  empty: { textAlign: "center", marginTop: 40, color: "#666" },
  banner: { padding: 12, color: "crimson", fontWeight: "600" },
  more: { padding: 16 },
  item: { flexDirection: "row", gap: 12, padding: 16, borderBottomWidth: 1, borderColor: "#eee" },
  dot: { width: 10, height: 10, borderRadius: 5, backgroundColor: "#111", marginTop: 6 },
  dotOff: { backgroundColor: "transparent" },
  body: { flex: 1, gap: 2 },
  title: { fontSize: 16 },
  bold: { fontWeight: "700" },
  time: { color: "#777", fontSize: 12 },
});
