import React, { useState } from "react";
import { View, Text, TextInput, Button, StyleSheet, ActivityIndicator } from "react-native";
import { login } from "../api";
import { useAuth } from "../auth";

const PHONE_RE = /^\+7\d{10}$/;

export default function LoginScreen() {
  const { signIn } = useAuth();
  const [phone, setPhone] = useState("+7");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const onSubmit = async () => {
    if (!PHONE_RE.test(phone)) return setError("Телефон в формате +7XXXXXXXXXX");
    if (password.length < 8) return setError("Пароль не короче 8 символов");

    setLoading(true);
    setError(null);
    try {
      const { token, role } = await login(phone, password);
      signIn(token, role);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Ошибка входа");
    } finally {
      setLoading(false);
    }
  };

  return (
    <View style={s.container}>
      <TextInput style={s.input} placeholder="Телефон" keyboardType="phone-pad"
        value={phone} onChangeText={setPhone} />
      <TextInput style={s.input} placeholder="Пароль" secureTextEntry
        value={password} onChangeText={setPassword} />
      {error && <Text style={s.error}>{error}</Text>}
      {loading ? <ActivityIndicator /> : <Button title="Войти" onPress={onSubmit} />}
    </View>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, justifyContent: "center", padding: 24, gap: 12 },
  input: { borderWidth: 1, borderColor: "#ccc", borderRadius: 8, padding: 12 },
  error: { color: "crimson" },
});