import { useState } from "react";
import {
  Alert,
  App,
  Button,
  Card,
  Input,
  InputNumber,
  Popconfirm,
  Space,
  Typography,
} from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { blockUser, unblockUser } from "../api/admin";
import { CourierApplicationsTable } from "../components/ApplicationsTables";
import { usePendingCouriers } from "../hooks/useModeration";

export function CouriersPage() {
  const { message } = App.useApp();
  const couriers = usePendingCouriers();
  const [userId, setUserId] = useState<number | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState<"block" | "unblock" | null>(null);
  const [toolError, setToolError] = useState<string | null>(null);
  const [lastResult, setLastResult] = useState<string | null>(null);

  const handleBlock = async () => {
    if (!userId || !reason.trim()) return;
    setBusy("block");
    setToolError(null);
    setLastResult(null);
    try {
      const res = await blockUser(userId, reason.trim());
      const released = res.released_orders.length
        ? ` Снято назначенных заказов: ${res.released_orders.map((id) => `#${id}`).join(", ")}.`
        : "";
      const text = `Пользователь #${res.user_id} заблокирован (статус: ${res.status}).${released}`;
      setLastResult(text);
      message.success(`Пользователь #${res.user_id} заблокирован`);
      if (res.released_orders.length) {
        message.info(
          `Заказы возвращены в «Создан»: ${res.released_orders.map((id) => `#${id}`).join(", ")}`,
        );
      }
    } catch (e) {
      const text = e instanceof Error ? e.message : "Не удалось заблокировать пользователя";
      setToolError(text);
      message.error(text);
    } finally {
      setBusy(null);
    }
  };

  const handleUnblock = async () => {
    if (!userId) return;
    setBusy("unblock");
    setToolError(null);
    setLastResult(null);
    try {
      const res = await unblockUser(userId, reason.trim() || undefined);
      setLastResult(`Пользователь #${res.user_id} разблокирован (статус: ${res.status}).`);
      message.success(`Пользователь #${res.user_id} разблокирован`);
    } catch (e) {
      const text = e instanceof Error ? e.message : "Не удалось разблокировать пользователя";
      setToolError(text);
      message.error(text);
    } finally {
      setBusy(null);
    }
  };

  const canBlock = Boolean(userId) && Boolean(reason.trim()) && busy === null;
  const canUnblock = Boolean(userId) && busy === null;

  return (
    <div>
      <div className="page-title-row">
        <div>
          <Typography.Title level={3}>Курьеры</Typography.Title>
          <Typography.Text type="secondary">
            Блокировка пользователей и заявки курьеров на модерацию
          </Typography.Text>
        </div>
        <Button icon={<ReloadOutlined />} onClick={couriers.reload}>
          Обновить заявки
        </Button>
      </div>

      <Space direction="vertical" size="middle" style={{ width: "100%" }}>
        <Alert
          type="info"
          showIcon
          message="Справочник всех курьеров в API пока не предусмотрен"
          description="Доступны очередь заявок и блокировка пользователя по ID. ID пользователя (users.id) — не то же самое, что courier_id (ID профиля курьера в заказах)."
        />

        <Card title="Блокировка / разблокировка пользователя">
          {toolError && (
            <Alert
              type="error"
              showIcon
              message={toolError}
              style={{ marginBottom: 12 }}
            />
          )}
          {lastResult && (
            <Alert
              type="success"
              showIcon
              message={lastResult}
              style={{ marginBottom: 12 }}
            />
          )}
          <Space wrap align="end" size="middle">
            <div>
              <div>
                <Typography.Text strong>ID пользователя (users.id)</Typography.Text>
              </div>
              <InputNumber
                min={1}
                precision={0}
                value={userId}
                onChange={(value) => setUserId(typeof value === "number" ? value : null)}
                placeholder="Например, 42"
                style={{ width: 180, marginTop: 6 }}
              />
            </div>
            <div>
              <div>
                <Typography.Text strong>Причина / комментарий</Typography.Text>
              </div>
              <Input
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="Обязательна для блокировки"
                maxLength={500}
                style={{ width: 340, marginTop: 6 }}
              />
            </div>
            <Popconfirm
              title="Заблокировать пользователя?"
              description={
                userId
                  ? `Пользователь #${userId}: ${reason.trim() || "причина не указана"}`
                  : "Укажите ID пользователя и причину"
              }
              okText="Заблокировать"
              cancelText="Отмена"
              okButtonProps={{ danger: true }}
              disabled={!canBlock}
              onConfirm={() => void handleBlock()}
            >
              <Button danger disabled={!canBlock} loading={busy === "block"}>
                Заблокировать
              </Button>
            </Popconfirm>
            <Popconfirm
              title="Разблокировать пользователя?"
              description={
                userId
                  ? `Пользователь #${userId} снова сможет пользоваться сервисом`
                  : "Укажите ID пользователя"
              }
              okText="Разблокировать"
              cancelText="Отмена"
              disabled={!canUnblock}
              onConfirm={() => void handleUnblock()}
            >
              <Button disabled={!canUnblock} loading={busy === "unblock"}>
                Разблокировать
              </Button>
            </Popconfirm>
          </Space>
          <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginTop: 12, marginBottom: 0 }}>
            При блокировке курьера его заказы в статусе «Назначен» возвращаются в
            «Создан»; «Забран» и «В пути» остаются за курьером. Разблокировать
            можно только заблокированного пользователя (не отклонённую заявку).
          </Typography.Paragraph>
        </Card>

        <Card title={`Заявки курьеров на модерации (${couriers.items.length})`}>
          <CourierApplicationsTable
            items={couriers.items}
            loading={couriers.loading}
            error={couriers.error}
            onReload={couriers.reload}
          />
        </Card>
      </Space>
    </div>
  );
}
