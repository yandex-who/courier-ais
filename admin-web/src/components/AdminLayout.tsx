import { useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  Avatar,
  Button,
  Layout,
  Menu,
  Space,
  Tag,
  Typography,
} from "antd";
import {
  AuditOutlined,
  BarChartOutlined,
  CarOutlined,
  DashboardOutlined,
  EnvironmentOutlined,
  LogoutOutlined,
  ShopOutlined,
  ShoppingOutlined,
  UserOutlined,
} from "@ant-design/icons";
import { useAuth } from "../auth/AuthContext";

const { Header, Sider, Content } = Layout;

const MENU_ITEMS = [
  { key: "/dashboard", icon: <DashboardOutlined />, label: "Дашборд" },
  { key: "/orders", icon: <ShoppingOutlined />, label: "Заказы" },
  { key: "/couriers", icon: <CarOutlined />, label: "Курьеры" },
  { key: "/partners", icon: <ShopOutlined />, label: "Партнёры" },
  { key: "/applications", icon: <AuditOutlined />, label: "Заявки" },
  { key: "/reports", icon: <BarChartOutlined />, label: "Отчёты" },
  { key: "/map", icon: <EnvironmentOutlined />, label: "Карта" },
];

function selectedMenuKey(pathname: string): string {
  const match = MENU_ITEMS.find(
    (item) => pathname === item.key || pathname.startsWith(`${item.key}/`),
  );
  return match?.key ?? "/dashboard";
}

export function AdminLayout() {
  const [collapsed, setCollapsed] = useState(false);
  const { user, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  const handleLogout = async () => {
    await logout();
    navigate("/login", { replace: true });
  };

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Sider
        breakpoint="lg"
        collapsedWidth={64}
        collapsible
        collapsed={collapsed}
        onCollapse={setCollapsed}
        theme="light"
        width={228}
      >
        <div className="sider-logo">
          <span className="sider-logo-mark">АИС</span>
          {!collapsed && (
            <div className="sider-logo-text">
              <div>Курьерская АИС</div>
              <div className="sider-logo-sub">Админ-панель</div>
            </div>
          )}
        </div>
        <Menu
          theme="light"
          mode="inline"
          selectedKeys={[selectedMenuKey(location.pathname)]}
          items={MENU_ITEMS}
          onClick={({ key }) => navigate(key)}
        />
      </Sider>
      <Layout>
        <Header className="app-header">
          <Typography.Text className="app-header-title">
            Панель администратора
          </Typography.Text>
          <Space size="middle" className="app-header-user">
            <Avatar size="small" icon={<UserOutlined />} />
            <div className="app-header-user-text">
              <div className="app-header-user-name">{user?.name}</div>
              <div className="app-header-user-email">{user?.email}</div>
            </div>
            <Tag className="mono-tag mono-tag--solid">admin</Tag>
            <Button
              icon={<LogoutOutlined />}
              onClick={() => void handleLogout()}
            >
              Выйти
            </Button>
          </Space>
        </Header>
        <Content className="app-content">
          <Outlet />
        </Content>
      </Layout>
    </Layout>
  );
}
