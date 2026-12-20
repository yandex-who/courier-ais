import React from "react";
import { StyleSheet, Text, TouchableOpacity, View } from "react-native";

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
  label: { color: "#555", fontSize: 12 },
  row: { flexDirection: "row", gap: 8 },
  item: { flex: 1, padding: 12, borderWidth: 1, borderColor: "#ccc", borderRadius: 8, alignItems: "center" },
  itemOn: { backgroundColor: "#111", borderColor: "#111" },
  text: { color: "#111" },
  textOn: { color: "#fff", fontWeight: "600" },
});
