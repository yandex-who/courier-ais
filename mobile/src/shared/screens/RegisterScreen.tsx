import React, { useState } from "react";
import { ActivityIndicator, Button, ScrollView, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../../App";
import { api } from "../api";
import Field from "../components/Field";
import { useAuth } from "../auth";
import { fieldErrors, registerSchema } from "../validation";
import { colors } from "../theme";

type Props = NativeStackScreenProps<RootStackParamList, "Register">;
type FormRole = "client" | "courier";

export default function RegisterScreen(_: Props) {
  const { signIn } = useAuth();
  const [role, setRole] = useState<FormRole>("client");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("+7");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const onSubmit = async () => {
    setFormError(null);
    const parsed = registerSchema.safeParse({ name, email, phone, password, role });
    if (!parsed.success) return setErrors(fieldErrors(parsed.error.issues)); // до сети не доходим
    setErrors({});

    setLoading(true);
    try {
      await api.register(parsed.data);
    } catch (e) {
      setFormError(e instanceof Error ? e.message : "Не удалось зарегистрироваться");
      setLoading(false);
      return;
    }

    try {
      // Вход для обеих ролей. Курьера с неподтверждённой заявкой App.tsx сам покажет на экране «Заявка на рассмотрении»
      await signIn(parsed.data.email, parsed.data.password);
    } catch (e) {
      const reason = e instanceof Error ? e.message : "ошибка входа";
      setFormError(`Аккаунт создан, но войти не удалось: ${reason}. Попробуйте войти на экране входа.`);
    } finally {
      setLoading(false);
    }
  };


  return (
    <ScrollView contentContainerStyle={s.container} keyboardShouldPersistTaps="handled">
      <View style={s.roles}>
        {(["client", "courier"] as const).map((r) => (
          <TouchableOpacity key={r} style={[s.role, role === r && s.roleOn]} onPress={() => setRole(r)}>
            <Text style={role === r ? s.roleTextOn : undefined}>{r === "client" ? "Клиент" : "Курьер"}</Text>
          </TouchableOpacity>
        ))}
      </View>
      <Field label="Имя" value={name} onChangeText={setName} autoCapitalize="words" error={errors.name} />
      <Field label="Email" keyboardType="email-address" value={email} onChangeText={setEmail} error={errors.email} />
      <Field label="Телефон" keyboardType="phone-pad" value={phone} onChangeText={setPhone} error={errors.phone} />
      <Field label="Пароль (от 8 символов, буквы и цифры)" secureTextEntry value={password} onChangeText={setPassword} error={errors.password} />
      {formError ? <Text style={s.error}>{formError}</Text> : null}
      {loading ? <ActivityIndicator color={colors.text} /> : <Button color={colors.text} title="Зарегистрироваться" onPress={onSubmit} />}
    </ScrollView>
  );
}

const s = StyleSheet.create({
  container: { flexGrow: 1, justifyContent: "center", padding: 24, gap: 12 },
  title: { fontSize: 20, fontWeight: "700" },
  error: { color: colors.text, fontWeight: "700" },
  roles: { flexDirection: "row", gap: 8 },
  role: { flex: 1, padding: 12, borderWidth: 1, borderColor: colors.border, borderRadius: 8, alignItems: "center" },
  roleOn: { backgroundColor: colors.text, borderColor: colors.text },
  roleTextOn: { color: colors.bg },
});
