import React, { useEffect } from "react";
import { StyleSheet, Text, View } from "react-native";
import { useAuth } from "./auth";

/** Заголовок экрана, необязательный элемент справа (например, колокольчик) и кнопка «Выйти». */
export function useHeader(
  navigation: { setOptions: (options: object) => void },
  title: string,
  right?: React.ReactNode,
) {
  const { signOut } = useAuth();
  useEffect(() => {
    navigation.setOptions({
      title,
      headerRight: () => (
        <View style={s.row}>
          {right}
          <Text onPress={() => void signOut()}>Выйти</Text>
        </View>
      ),
    });
  }, [navigation, title, signOut, right]);
}

const s = StyleSheet.create({
  row: { flexDirection: "row", alignItems: "center", gap: 16 },
});
