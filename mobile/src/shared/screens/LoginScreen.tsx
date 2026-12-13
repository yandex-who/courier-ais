import React, { useState } from "react";
import { ActivityIndicator, Button, ScrollView, StyleSheet, Text } from "react-native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../../App";
import Field from "../components/Field";
import { useAuth } from "../auth";
import { fieldErrors, loginSchema } from "../validation";

type Props = NativeStackScreenProps<RootStackParamList, "Login">;

export default function LoginScreen({ navigation }: Props) {
  const { signIn, notice } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const onSubmit = async () => {
    setFormError(null);
    const parsed = loginSchema.safeParse({ email, password });
    if (!parsed.success) return setErrors(fieldErrors(parsed.error.issues)); // до сети не доходим
    setErrors({});

    setLoading(true);
    try {
      await signIn(parsed.data.email, parsed.data.password);
    } catch (e) {
      setFormError(e instanceof Error ? e.message : "Ошибка входа");
    } finally {
      setLoading(false);
    }
  };

  return (
    <ScrollView contentContainerStyle={s.container} keyboardShouldPersistTaps="handled">
      {notice ? <Text style={s.notice}>{notice}</Text> : null}
      <Field label="Email" keyboardType="email-address" value={email} onChangeText={setEmail} error={errors.email} />
      <Field label="Пароль" secureTextEntry value={password} onChangeText={setPassword} error={errors.password} />
      {formError ? <Text style={s.error}>{formError}</Text> : null}
      {loading ? <ActivityIndicator /> : <Button title="Войти" onPress={onSubmit} />}
      <Button title="Регистрация" onPress={() => navigation.navigate("Register")} disabled={loading} />
    </ScrollView>
  );
}

const s = StyleSheet.create({
  container: { flexGrow: 1, justifyContent: "center", padding: 24, gap: 12 },
  notice: { color: "#8a5a00", backgroundColor: "#fff4d6", padding: 10, borderRadius: 8 },
  error: { color: "crimson" },
});
