import { useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { Alert, Button, Card, Form, Input, Spin, Typography } from "antd";
import { LockOutlined, MailOutlined } from "@ant-design/icons";
import { useAuth } from "../auth/AuthContext";

type LocationState = { from?: string } | null;

export function LoginPage() {
  const { user, ready, login } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!ready) {
    return (
      <div className="fullscreen-center">
        <Spin size="large" />
      </div>
    );
  }

  if (user) {
    const from = (location.state as LocationState)?.from;
    return <Navigate to={from && from !== "/login" ? from : "/dashboard"} replace />;
  }

  const handleFinish = async (values: { email: string; password: string }) => {
    setLoading(true);
    setError(null);
    try {
      await login(values.email.trim(), values.password);
      const from = (location.state as LocationState)?.from;
      navigate(from && from !== "/login" ? from : "/dashboard", { replace: true });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось войти");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="login-page">
      <Card className="login-card" bordered={false}>
        <div className="login-brand">
          <div className="login-brand-mark">АИС</div>
          <Typography.Title level={3} style={{ margin: 0 }}>
            Курьерская АИС
          </Typography.Title>
          <Typography.Text type="secondary">Панель администратора</Typography.Text>
        </div>

        {error && (
          <Alert
            type="error"
            showIcon
            message={error}
            style={{ marginBottom: 16 }}
          />
        )}

        <Form layout="vertical" onFinish={(values) => void handleFinish(values)}>
          <Form.Item
            label="Email"
            name="email"
            rules={[
              { required: true, message: "Введите email" },
              { type: "email", message: "Некорректный email" },
            ]}
          >
            <Input
              prefix={<MailOutlined />}
              placeholder="admin@example.com"
              autoComplete="username"
              size="large"
            />
          </Form.Item>
          <Form.Item
            label="Пароль"
            name="password"
            rules={[{ required: true, message: "Введите пароль" }]}
          >
            <Input.Password
              prefix={<LockOutlined />}
              placeholder="Пароль"
              autoComplete="current-password"
              size="large"
            />
          </Form.Item>
          <Button
            type="primary"
            htmlType="submit"
            block
            size="large"
            loading={loading}
          >
            Войти
          </Button>
        </Form>

        <Typography.Paragraph
          type="secondary"
          className="login-hint"
        >
          Нет аккаунта администратора в локальной БД? Запустите{" "}
          <Typography.Text code>npm run seed:admin</Typography.Text> — будут
          созданы <Typography.Text code>admin@example.com</Typography.Text> /{" "}
          <Typography.Text code>Admin12345</Typography.Text>.
        </Typography.Paragraph>
      </Card>
    </div>
  );
}
