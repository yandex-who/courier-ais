import React from "react";
import { ActivityIndicator, StyleSheet, Text, TouchableOpacity } from "react-native";
import { colors } from "../theme";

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
      {loading ? <ActivityIndicator color={kind === "primary" ? colors.bg : colors.text} /> : (
        <Text style={[s.text, kind !== "primary" && s.textDark]}>{title}</Text>
      )}
    </TouchableOpacity>
  );
}

const s = StyleSheet.create({
  btn: { minHeight: 56, borderRadius: 12, alignItems: "center", justifyContent: "center", paddingHorizontal: 16 },
  primary: { backgroundColor: colors.text },
  danger: { backgroundColor: colors.bg, borderWidth: 2, borderColor: colors.border },
  secondary: { backgroundColor: colors.surface },
  blocked: { opacity: 0.5 },
  text: { color: colors.bg, fontSize: 18, fontWeight: "600" },
  textDark: { color: colors.text },
});
