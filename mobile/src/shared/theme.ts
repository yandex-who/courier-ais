// Чёрно-белая тема приложения: только чёрный, белый и нейтральные серые, никаких цветных акцентов.
// Меняете оформление здесь (и в styles экранов, где цвета берутся из colors), а не «по месту».
import { DefaultTheme, Theme } from "@react-navigation/native";

export const colors = {
  bg: "#ffffff",
  surface: "#f2f2f2", // подложка секций и второстепенных кнопок
  text: "#000000",
  textMuted: "#555555",
  textFaint: "#777777",
  line: "#dddddd", // разделители списков
  border: "#000000", // рамки полей и кнопок
  overlay: "rgba(0,0,0,0.5)",
} as const;

export const navTheme: Theme = {
  ...DefaultTheme,
  colors: {
    ...DefaultTheme.colors,
    primary: colors.text,
    background: colors.bg,
    card: colors.bg,
    text: colors.text,
    border: colors.border,
    notification: colors.text,
  },
};
