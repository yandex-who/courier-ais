import React from "react";
import { Button, StyleSheet, Text, View } from "react-native";
import { useAuth } from "../auth";
import { colors } from "../theme";

// Курьер с неподтверждённой заявкой: показывается вместо списка заказов (гейт в App.tsx)
export default function PendingScreen() {
  const { signOut } = useAuth();
  return (
    <View style={s.container}>
      <Text style={s.title}>Заявка на рассмотрении</Text>
      <Text style={s.text}>
        Администратор проверяет вашу заявку. Заказы станут доступны после подтверждения: войдите в приложение
        снова позже.
      </Text>
      <Button color={colors.text} title="Выйти" onPress={() => void signOut()} />
    </View>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, justifyContent: "center", padding: 24, gap: 12 },
  title: { fontSize: 20, fontWeight: "700" },
  text: { color: colors.textMuted },
});
