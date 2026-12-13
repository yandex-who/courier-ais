import React from "react";
import { StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { useAuth } from "./auth";
import { USE_MOCK } from "./config";
import type { Role } from "./domain";

const ROLES: { role: Role; label: string }[] = [
  { role: "client", label: "Клиент" },
  { role: "courier", label: "Курьер" },
];

/** Переключатель вида клиент/курьер для проверки экранов на Prism. Только в dev-сборке и только на моках. */
export default function DevRoleBar() {
  const { user, setDevRole } = useAuth();
  if (!__DEV__ || !USE_MOCK || !user) return null;

  return (
    <View style={s.bar}>
      <Text style={s.hint}>Вид (только моки):</Text>
      {ROLES.map(({ role, label }) => (
        <TouchableOpacity key={role} style={[s.btn, user.role === role && s.btnOn]} onPress={() => setDevRole(role)}>
          <Text style={user.role === role ? s.textOn : s.text}>{label}</Text>
        </TouchableOpacity>
      ))}
    </View>
  );
}

const s = StyleSheet.create({
  bar: { flexDirection: "row", alignItems: "center", gap: 8, padding: 8, paddingBottom: 20, backgroundColor: "#222" },
  hint: { color: "#aaa", fontSize: 12 },
  btn: { paddingVertical: 6, paddingHorizontal: 12, borderRadius: 6, borderWidth: 1, borderColor: "#666" },
  btnOn: { backgroundColor: "#2563eb", borderColor: "#2563eb" },
  text: { color: "#ddd" },
  textOn: { color: "#fff" },
});
