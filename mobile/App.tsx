import React from "react";
import { ActivityIndicator, View } from "react-native";
import { NavigationContainer } from "@react-navigation/native";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { AuthProvider, useAuth } from "./src/shared/auth";
import DevRoleBar from "./src/shared/DevRoleBar";
import LoginScreen from "./src/shared/screens/LoginScreen";
import RegisterScreen from "./src/shared/screens/RegisterScreen";
import ClientOrdersScreen from "./src/client/OrdersScreen";
import CourierOrdersScreen from "./src/courier/CourierOrdersScreen";
import PendingScreen from "./src/shared/screens/PendingScreen";
import { isCourierPending } from "./src/shared/domain";
import CourierOrderScreen from "./src/courier/CourierOrderScreen";
import AdminNoticeScreen from "./src/shared/screens/AdminNoticeScreen";
import OrderScreen from "./src/shared/screens/OrderScreen";
import OrderFormScreen from "./src/client/OrderFormScreen";
import NotificationsScreen from "./src/client/NotificationsScreen";
import { colors, navTheme } from "./src/shared/theme";

export type RootStackParamList = {
  Login: undefined;
  Register: undefined;
  Pending: undefined;
  Orders: undefined;
  Order: { id: number };
  CourierOrder: { id: number };
  OrderForm: { id?: number } | undefined; // без id — новый заказ, с id — изменение
  Notifications: undefined;
};

const Stack = createNativeStackNavigator<RootStackParamList>();

function Routes() {
  const { status, user } = useAuth();
  const pending = isCourierPending(user); // гейт по статусу курьера: в одном месте, для /me и /register
  const Orders =
    user?.role === "courier" ? CourierOrdersScreen : user?.role === "admin" ? AdminNoticeScreen : ClientOrdersScreen;

  if (status === "loading") {
    return (
      <View style={{ flex: 1, justifyContent: "center" }}>
        <ActivityIndicator color={colors.text} />
      </View>
    );
  }

  return (
    <View style={{ flex: 1 }}>
      <View style={{ flex: 1 }}>
        <Stack.Navigator>
          {status === "signedIn" && pending ? (
            <Stack.Screen name="Pending" component={PendingScreen} options={{ title: "Заявка" }} />
          ) : status === "signedIn" ? (
            <>
              <Stack.Screen name="Orders" component={Orders} options={{ title: "Заказы" }} />
              <Stack.Screen name="Order" component={OrderScreen} options={{ title: "Заказ" }} />
              <Stack.Screen name="CourierOrder" component={CourierOrderScreen} options={{ title: "Заказ" }} />
              <Stack.Screen name="OrderForm" component={OrderFormScreen} options={{ title: "Новый заказ" }} />
              <Stack.Screen name="Notifications" component={NotificationsScreen} options={{ title: "Уведомления" }} />
            </>
          ) : (
            <>
              <Stack.Screen name="Login" component={LoginScreen} options={{ title: "Вход" }} />
              <Stack.Screen name="Register" component={RegisterScreen} options={{ title: "Регистрация" }} />
            </>
          )}
        </Stack.Navigator>
      </View>
      <DevRoleBar />
    </View>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <NavigationContainer theme={navTheme}>
        <Routes />
      </NavigationContainer>
    </AuthProvider>
  );
}