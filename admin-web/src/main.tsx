import React from "react";
import { createRoot } from "react-dom/client";
import { App as AntdApp, ConfigProvider } from "antd";
import ruRU from "antd/locale/ru_RU";
import dayjs from "dayjs";
import "dayjs/locale/ru";
import App from "./App";
import "./styles.css";

dayjs.locale("ru");

// Чёрно-белая тема в одном стиле с мобильным приложением:
// только чёрный, белый и нейтральные серые, без цветных акцентов.
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ConfigProvider
      locale={ruRU}
      theme={{
        token: {
          colorPrimary: "#000000",
          colorInfo: "#000000",
          colorSuccess: "#000000",
          colorWarning: "#555555",
          colorError: "#000000",
          colorLink: "#000000",
          colorLinkHover: "#555555",
          colorLinkActive: "#000000",
          colorText: "#000000",
          colorTextSecondary: "#555555",
          colorTextTertiary: "#777777",
          colorTextQuaternary: "#999999",
          colorBorder: "#000000",
          colorBorderSecondary: "#dddddd",
          colorBgLayout: "#ffffff",
          colorBgContainer: "#ffffff",
          colorBgElevated: "#ffffff",
          colorFillAlter: "#f2f2f2",
          colorFillSecondary: "#f2f2f2",
          colorFillTertiary: "#f2f2f2",
          colorFillQuaternary: "#f7f7f7",
          borderRadius: 12,
          borderRadiusLG: 16,
          borderRadiusSM: 8,
          controlHeight: 40,
          fontFamily:
            '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif',
        },
        components: {
          Layout: {
            headerBg: "#ffffff",
            siderBg: "#ffffff",
            bodyBg: "#ffffff",
            headerHeight: 64,
          },
          Menu: {
            itemBg: "#ffffff",
            itemColor: "#000000",
            itemHoverBg: "#f2f2f2",
            itemHoverColor: "#000000",
            itemSelectedBg: "#000000",
            itemSelectedColor: "#ffffff",
            itemBorderRadius: 10,
            subMenuItemBg: "#ffffff",
          },
          Card: {
            colorBorderSecondary: "#000000",
            headerBg: "#ffffff",
          },
          Table: {
            headerBg: "#f2f2f2",
            headerColor: "#000000",
            borderColor: "#dddddd",
            rowHoverBg: "#f2f2f2",
            headerSplitColor: "#dddddd",
          },
          Button: {
            primaryShadow: "none",
            defaultShadow: "none",
            dangerShadow: "none",
            fontWeight: 600,
            controlHeight: 40,
            controlHeightSM: 30,
            controlHeightLG: 48,
          },
          Input: {
            activeShadow: "none",
            hoverBorderColor: "#000000",
            activeBorderColor: "#000000",
          },
          Modal: {
            contentBg: "#ffffff",
            headerBg: "#ffffff",
          },
          Tag: {
            defaultBg: "#ffffff",
            defaultColor: "#000000",
          },
          Timeline: {
            dotBg: "#ffffff",
            tailColor: "#dddddd",
          },
          Descriptions: {
            labelBg: "#f2f2f2",
          },
        },
      }}
    >
      <AntdApp>
        <App />
      </AntdApp>
    </ConfigProvider>
  </React.StrictMode>,
);
