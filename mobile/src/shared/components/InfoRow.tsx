import React from "react";
import { StyleSheet, Text, View } from "react-native";
import { colors } from "../theme";

export default function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <View style={s.row}>
      <Text style={s.label}>{label}</Text>
      <Text style={s.value}>{value}</Text>
    </View>
  );
}

const s = StyleSheet.create({
  row: { gap: 2 },
  label: { color: colors.textFaint, fontSize: 12 },
  value: { fontSize: 16 },
});
