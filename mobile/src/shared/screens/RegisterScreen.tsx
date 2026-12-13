import React, { useState } from "react";
import { ActivityIndicator, Button, ScrollView, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../../App";
import { api } from "../api";
import Field from "../components/Field";
import { useAuth } from "../auth";
import { fieldErrors, registerSchema } from "../validation";

type Props = NativeStackScreenProps<RootStackParamList, "Register">;
type FormRole = "client" | "courier";

export default function RegisterScreen({ navigation }: Props) {
  const { signIn } = useAuth();
  const [role, setRole] = useState<FormRole>("client");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("+7");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [courierSent, setCourierSent] = useState(false);

  const onSubmit = async () => {
    setFormError(null);
    const parsed = registerSchema.safeParse({ name, email, phone, password, role });
    if (!parsed.success) return setErrors(fieldErrors(parsed.error.issues)); // до сети не доходим
    setErrors({});

    setLoading(true);
    try {
      await api.register(parsed.data);
      if (parsed.data.role === "courier") {
        setCourierSent(true); // курьер ждёт подтверждения администратора
      } else {
        await signIn(parsed.data.email, parsed.data.password); // клиент активен сразу
      }
    } catch (e) {
      setFormError(e instanceof Error ? e.message : "Не удалось зарегистрироваться");
    } finally {
      setLoading(false);
    }
  };

  if (courierSent) {
    return (
      <View style={s.container}>
        <Text style={s.title}>Заявка отправлена</Text>
        <Text>Статус: «Ожидает подтверждения». Заказы появятся после проверки администратором.</Text>
        <Button title="К входу" onPress={() => navigation.navigate("Login")} />
      </View>
    );
  }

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
      <Field label="Пароль (от 8 символов)" secureTextEntry value={password} onChangeText={setPassword} error={errors.password} />
      {formError ? <Text style={s.error}>{formError}</Text> : null}
      {loading ? <ActivityIndicator /> : <Button title="Зарегистрироваться" onPress={onSubmit} />}
    </ScrollView>
  );
}

const s = StyleSheet.create({
  container: { flexGrow: 1, justifyContent: "center", padding: 24, gap: 12 },
  title: { fontSize: 20, fontWeight: "700" },
  error: { color: "crimson" },
  roles: { flexDirection: "row", gap: 8 },
  role: { flex: 1, padding: 12, borderWidth: 1, borderColor: "#ccc", borderRadius: 8, alignItems: "center" },
  roleOn: { backgroundColor: "#2563eb", borderColor: "#2563eb" },
  roleTextOn: { color: "#fff" },
});
