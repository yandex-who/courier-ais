import React from "react";
import { StyleSheet, Text, TextInput, TextInputProps, View } from "react-native";

type Props = TextInputProps & { label: string; error?: string };

export default function Field({ label, error, ...input }: Props) {
  return (
    <View style={s.wrap}>
      <Text style={s.label}>{label}</Text>
      <TextInput style={[s.input, error ? s.inputError : null]} autoCapitalize="none" {...input} />
      {error ? <Text style={s.error}>{error}</Text> : null}
    </View>
  );
}

const s = StyleSheet.create({
  wrap: { gap: 4 },
  label: { color: "#555", fontSize: 12 },
  input: { borderWidth: 1, borderColor: "#ccc", borderRadius: 8, padding: 12 },
  inputError: { borderColor: "crimson" },
  error: { color: "crimson", fontSize: 12 },
});
