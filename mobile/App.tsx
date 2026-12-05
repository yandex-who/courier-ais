import React from "react";
import { NavigationContainer } from "@react-navigation/native";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { AuthProvider, useAuth } from "./src/auth";
import LoginScreen from "./src/screens/LoginScreen";
import OrdersScreen from "./src/screens/OrdersScreen";
import OrderScreen from "./src/screens/OrderScreen";

export type RootStackParamList = {
  Login: undefined;
  Orders: undefined;
  Order: { id: string };
};

const Stack = createNativeStackNavigator<RootStackParamList>();

function Routes() {
  const { token } = useAuth();
  return (
    <Stack.Navigator>
      {token ? (
        <>
          <Stack.Screen name="Orders" component={OrdersScreen} options={{ title: "Заказы" }} />
          <Stack.Screen name="Order" component={OrderScreen} options={{ title: "Заказ" }} />
        </>
      ) : (
        <Stack.Screen name="Login" component={LoginScreen} options={{ title: "Вход" }} />
      )}
    </Stack.Navigator>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <NavigationContainer>
        <Routes />
      </NavigationContainer>
    </AuthProvider>
  );
}