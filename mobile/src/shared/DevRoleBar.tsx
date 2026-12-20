import React from "react";
import { StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { DevView, useAuth } from "./auth";
import { USE_MOCK } from "./config";
import { colors } from "./theme";

const VIEWS: { view: DevView; label: string }[] = [
  { view: "client", label: "Клиент" },
  { view: "courier", label: "Курьер" },
  { view: "courier_pending", label: "Курьер (ждёт)" },
];

/** Переключатель вида для проверки экранов на Prism. Только в dev-сборке и только на моках. */
export default function DevRoleBar() {
  const { user, setDevView } = useAuth();
  if (!__DEV__ || !USE_MOCK || !user) return null;

  const current: DevView =
    user.role === "courier" ? (user.status === "active" ? "courier" : "courier_pending") : "client";

  return (
    <View style={s.bar}>
      <Text style={s.hint}>Вид (моки):</Text>
      {VIEWS.map(({ view, label }) => (
        <TouchableOpacity key={view} style={[s.btn, current === view && s.btnOn]} onPress={() => setDevView(view)}>
          <Text style={current === view ? s.textOn : s.text}>{label}</Text>
        </TouchableOpacity>
      ))}
    </View>
  );
}

const s = StyleSheet.create({
  bar: { flexDirection: "row", alignItems: "center", gap: 6, padding: 8, paddingBottom: 20, backgroundColor: colors.text },
  hint: { color: colors.line, fontSize: 12 },
  btn: { paddingVertical: 6, paddingHorizontal: 10, borderRadius: 6, borderWidth: 1, borderColor: colors.textFaint },
  btnOn: { backgroundColor: colors.bg, borderColor: colors.bg },
  text: { color: colors.line, fontSize: 13 },
  textOn: { color: colors.text, fontSize: 13 },
});
