import React from "react";
import { Button, StyleSheet, Text, View } from "react-native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../../App";
import { useAuth } from "../auth";

type Props = NativeStackScreenProps<RootStackParamList, "Orders">;

// У администратора в приложении экранов нет: его рабочее место — веб-панель (M16)
export default function AdminNoticeScreen(_: Props) {
  const { signOut } = useAuth();
  return (
    <View style={s.center}>
      <Text>Панель администратора — в веб-версии.</Text>
      <Button title="Выйти" onPress={() => void signOut()} />
    </View>
  );
}

const s = StyleSheet.create({ center: { flex: 1, alignItems: "center", justifyContent: "center", gap: 12, padding: 24 } });
