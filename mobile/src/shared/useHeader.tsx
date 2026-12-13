import React, { useEffect } from "react";
import { Text } from "react-native";
import { useAuth } from "./auth";

/** Заголовок экрана списка и кнопка «Выйти» справа. */
export function useHeader(navigation: { setOptions: (options: object) => void }, title: string) {
  const { signOut } = useAuth();
  useEffect(() => {
    navigation.setOptions({
      title,
      headerRight: () => <Text onPress={() => void signOut()}>Выйти</Text>,
    });
  }, [navigation, title, signOut]);
}
