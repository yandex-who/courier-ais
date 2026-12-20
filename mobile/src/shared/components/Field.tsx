import React, { useState } from "react";
import { StyleSheet, Text, TextInput, TextInputProps, TouchableOpacity, View } from "react-native";
import { colors } from "../theme";

type Props = TextInputProps & { label: string; error?: string };

export default function Field({ label, error, secureTextEntry, ...input }: Props) {
  // «Глазик»: пароль по умолчанию скрыт, но его можно показать
  const [hidden, setHidden] = useState(true);

  return (
    <View style={s.wrap}>
      <Text style={s.label}>{label}</Text>
      <View>
        <TextInput
          style={[s.input, secureTextEntry ? s.inputWithToggle : null, error ? s.inputError : null]}
          autoCapitalize="none"
          secureTextEntry={secureTextEntry ? hidden : false}
          {...input}
        />
        {secureTextEntry ? (
          <TouchableOpacity style={s.toggle} onPress={() => setHidden((v) => !v)} accessibilityRole="button">
            <Text style={s.toggleText}>{hidden ? "Показать" : "Скрыть"}</Text>
          </TouchableOpacity>
        ) : null}
      </View>
      {error ? <Text style={s.error}>{error}</Text> : null}
    </View>
  );
}

const s = StyleSheet.create({
  wrap: { gap: 4 },
  label: { color: colors.textMuted, fontSize: 12 },
  input: { borderWidth: 1, borderColor: colors.border, borderRadius: 8, padding: 12 },
  inputWithToggle: { paddingRight: 84 },
  inputError: { borderWidth: 2 },
  toggle: { position: "absolute", right: 10, top: 0, bottom: 0, justifyContent: "center" },
  toggleText: { color: colors.text, fontSize: 13, fontWeight: "600" },
  error: { color: colors.text, fontSize: 12, fontWeight: "700" },
});
