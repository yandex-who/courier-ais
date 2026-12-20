import React from "react";
import { StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { colors } from "../theme";

type Props<T extends string> = {
  label?: string;
  options: ReadonlyArray<{ value: T; label: string }>;
  value: T;
  onChange: (value: T) => void;
};

/** Переключатель из нескольких вариантов в ряд (например, размер S / M / L). */
export default function Segmented<T extends string>({ label, options, value, onChange }: Props<T>) {
  return (
    <View style={s.wrap}>
      {label ? <Text style={s.label}>{label}</Text> : null}
      <View style={s.row}>
        {options.map((o) => (
          <TouchableOpacity
            key={o.value}
            style={[s.item, value === o.value && s.itemOn]}
            onPress={() => onChange(o.value)}
            activeOpacity={0.7}
          >
            <Text style={value === o.value ? s.textOn : s.text}>{o.label}</Text>
          </TouchableOpacity>
        ))}
      </View>
    </View>
  );
}

const s = StyleSheet.create({
  wrap: { gap: 4 },
  label: { color: colors.textMuted, fontSize: 12 },
  row: { flexDirection: "row", gap: 8 },
  item: { flex: 1, padding: 12, borderWidth: 1, borderColor: colors.border, borderRadius: 8, alignItems: "center" },
  itemOn: { backgroundColor: colors.text, borderColor: colors.text },
  text: { color: colors.text },
  textOn: { color: colors.bg, fontWeight: "600" },
});
