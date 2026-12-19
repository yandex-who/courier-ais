import React from "react";
import { StyleSheet, Text, TextInput, TextInputProps, View } from "react-native";
import { colors } from "../theme";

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
  label: { color: colors.textMuted, fontSize: 12 },
  input: { borderWidth: 1, borderColor: colors.border, borderRadius: 8, padding: 12 },
  inputError: { borderWidth: 2 },
  error: { color: colors.text, fontSize: 12, fontWeight: "700" },
});
