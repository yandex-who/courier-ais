import React from "react";
import { ActivityIndicator, StyleSheet, Text, TouchableOpacity } from "react-native";

type Props = {
  title: string;
  onPress: () => void;
  kind?: "primary" | "secondary" | "danger";
  disabled?: boolean;
  loading?: boolean;
};

/** Крупная кнопка для курьера (БТ-15): высота ≥ 56, крупный текст. На время запроса блокируется. */
export default function BigButton({ title, onPress, kind = "primary", disabled, loading }: Props) {
  const blocked = disabled || loading;
  return (
    <TouchableOpacity
      style={[s.btn, s[kind], blocked && s.blocked]}
      onPress={onPress}
      disabled={blocked}
      activeOpacity={0.7}
    >
      {loading ? <ActivityIndicator color={kind === "secondary" ? "#222" : "#fff"} /> : (
        <Text style={[s.text, kind === "secondary" && s.textDark]}>{title}</Text>
      )}
    </TouchableOpacity>
  );
}

const s = StyleSheet.create({
  btn: { minHeight: 56, borderRadius: 12, alignItems: "center", justifyContent: "center", paddingHorizontal: 16 },
  primary: { backgroundColor: "#2563eb" },
  danger: { backgroundColor: "#dc2626" },
  secondary: { backgroundColor: "#e5e7eb" },
  blocked: { opacity: 0.5 },
  text: { color: "#fff", fontSize: 18, fontWeight: "600" },
  textDark: { color: "#222" },
});
