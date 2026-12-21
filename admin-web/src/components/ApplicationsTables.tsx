import { useState } from "react";
import { Alert, App, Button, Space, Table, Tag, Typography } from "antd";
import type { TableColumnsType } from "antd";
import { CheckOutlined, CloseOutlined } from "@ant-design/icons";
import {
  approveCourier,
  approvePartner,
  rejectCourier,
  rejectPartner,
} from "../api/admin";
import type { PendingCourier, PendingPartner, PartnerModerationResponse } from "../api/types";
import { formatDateTime } from "../utils/format";
import {
  PARTNER_STATUS_LABELS,
  USER_STATUS_LABELS,
  moderationStatusTagClass,
} from "../utils/labels";
import { ReasonModal } from "./ReasonModal";
import { ApiKeyModal } from "./ApiKeyModal";

type TableProps<T> = {
  items: T[];
  loading: boolean;
  error: string | null;
  onReload: () => void;
};

function extractApiKey(res: PartnerModerationResponse): string | null {
  const value = res.api_key ?? res.api_key_plain ?? res.key;
  return typeof value === "string" && value.length > 0 ? value : null;
}

// =====================================================================
// Заявки курьеров
// =====================================================================

type CourierAction = {
  type: "approve" | "reject";
  record: PendingCourier;
};

export function CourierApplicationsTable({
  items,
  loading,
  error,
  onReload,
}: TableProps<PendingCourier>) {
  const { message } = App.useApp();
  const [action, setAction] = useState<CourierAction | null>(null);
  const [actionLoading, setActionLoading] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const openAction = (type: "approve" | "reject", record: PendingCourier) => {
    setActionError(null);
    setAction({ type, record });
  };

  const handleConfirm = async (value: string) => {
    if (!action) return;
    setActionLoading(true);
    setActionError(null);
    try {
      if (action.type === "approve") {
        await approveCourier(action.record.user_id, value || undefined);
        message.success(`Заявка курьера ${action.record.name} одобрена`);
      } else {
        await rejectCourier(action.record.user_id, value);
        message.success(`Заявка курьера ${action.record.name} отклонена`);
      }
      setAction(null);
      onReload();
    } catch (e) {
      const text = e instanceof Error ? e.message : "Не удалось выполнить действие";
      setActionError(text);
      message.error(text);
    } finally {
      setActionLoading(false);
    }
  };

  const columns: TableColumnsType<PendingCourier> = [
    {
      title: "ID заявки",
      dataIndex: "user_id",
      width: 100,
      render: (id: number) => `#${id}`,
    },
    { title: "Курьер", dataIndex: "name" },
    { title: "Телефон", dataIndex: "phone" },
    { title: "Email", dataIndex: "email" },
    {
      title: "Статус",
      dataIndex: "status",
      width: 170,
      render: (status: string) => (
        <Tag className={moderationStatusTagClass(status)}>
          {USER_STATUS_LABELS[status] ?? status}
        </Tag>
      ),
    },
    {
      title: "Дата заявки",
      dataIndex: "created_at",
      width: 170,
      render: (value: string) => formatDateTime(value),
    },
    {
      title: "Действия",
      key: "actions",
      width: 210,
      fixed: "right",
      render: (_, record) => (
        <Space size="small" wrap>
          <Button
            size="small"
            type="primary"
            icon={<CheckOutlined />}
            onClick={() => openAction("approve", record)}
          >
            Одобрить
          </Button>
          <Button
            size="small"
            danger
            icon={<CloseOutlined />}
            onClick={() => openAction("reject", record)}
          >
            Отклонить
          </Button>
        </Space>
      ),
    },
  ];

  return (
    <>
      {error && (
        <Alert
          type="error"
          showIcon
          message="Не удалось загрузить заявки курьеров"
          description={error}
          action={
            <Button size="small" onClick={onReload}>
              Повторить
            </Button>
          }
          style={{ marginBottom: 12 }}
        />
      )}
      <Table<PendingCourier>
        rowKey="user_id"
        columns={columns}
        dataSource={items}
        loading={loading}
        pagination={false}
        size="middle"
        scroll={{ x: 960 }}
        locale={{
          emptyText: loading ? "Загрузка…" : "Заявок курьеров на модерации нет",
        }}
      />
      <ReasonModal
        open={Boolean(action)}
        title={
          action?.type === "approve"
            ? `Одобрить курьера ${action.record.name}?`
            : `Отклонить заявку ${action?.record.name ?? ""}?`
        }
        description={
          action
            ? `Заявка #${action.record.user_id}, ${action.record.email}. ${
                action.type === "approve"
                  ? "Курьер сможет открыть смену и получать заказы."
                  : "Пользователь получит статус «Отклонён»; профиль курьера будет удалён."
              }`
            : undefined
        }
        label={
          action?.type === "approve"
            ? "Комментарий (необязательно)"
            : "Причина отклонения"
        }
        placeholder={
          action?.type === "approve"
            ? "Например, документы проверены"
            : "Например, некорректные данные"
        }
        required={action?.type === "reject"}
        confirmText={action?.type === "approve" ? "Одобрить" : "Отклонить"}
        danger={action?.type === "reject"}
        loading={actionLoading}
        error={actionError}
        onCancel={() => {
          if (!actionLoading) {
            setAction(null);
            setActionError(null);
          }
        }}
        onConfirm={(value) => void handleConfirm(value)}
      />
    </>
  );
}

// =====================================================================
// Заявки партнёров
// =====================================================================

type PartnerAction = {
  type: "approve" | "reject";
  record: PendingPartner;
};

export function PartnerApplicationsTable({
  items,
  loading,
  error,
  onReload,
}: TableProps<PendingPartner>) {
  const { message } = App.useApp();
  const [action, setAction] = useState<PartnerAction | null>(null);
  const [actionLoading, setActionLoading] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [keyState, setKeyState] = useState<{ partnerName: string; key: string } | null>(
    null,
  );

  const openAction = (type: "approve" | "reject", record: PendingPartner) => {
    setActionError(null);
    setAction({ type, record });
  };

  const handleConfirm = async (value: string) => {
    if (!action) return;
    setActionLoading(true);
    setActionError(null);
    try {
      if (action.type === "approve") {
        const res = await approvePartner(action.record.partner_id, value || undefined);
        message.success(`Заявка партнёра ${action.record.name} одобрена`);
        const key = extractApiKey(res);
        if (key) {
          // Ключ показываем один раз — хранится только в состоянии компонента.
          setKeyState({ partnerName: action.record.name, key });
        }
      } else {
        await rejectPartner(action.record.partner_id, value);
        message.success(`Заявка партнёра ${action.record.name} отклонена`);
      }
      setAction(null);
      onReload();
    } catch (e) {
      const text = e instanceof Error ? e.message : "Не удалось выполнить действие";
      setActionError(text);
      message.error(text);
    } finally {
      setActionLoading(false);
    }
  };

  const columns: TableColumnsType<PendingPartner> = [
    {
      title: "ID партнёра",
      dataIndex: "partner_id",
      width: 120,
      render: (id: number) => `#${id}`,
    },
    { title: "Партнёр", dataIndex: "name" },
    {
      title: "Статус",
      dataIndex: "status",
      width: 170,
      render: (status: string) => (
        <Tag className={moderationStatusTagClass(status)}>
          {PARTNER_STATUS_LABELS[status] ?? status}
        </Tag>
      ),
    },
    {
      title: "Дата заявки",
      dataIndex: "created_at",
      width: 170,
      render: (value: string) => formatDateTime(value),
    },
    {
      title: "Действия",
      key: "actions",
      width: 210,
      fixed: "right",
      render: (_, record) => (
        <Space size="small" wrap>
          <Button
            size="small"
            type="primary"
            icon={<CheckOutlined />}
            onClick={() => openAction("approve", record)}
          >
            Одобрить
          </Button>
          <Button
            size="small"
            danger
            icon={<CloseOutlined />}
            onClick={() => openAction("reject", record)}
          >
            Отклонить
          </Button>
        </Space>
      ),
    },
  ];

  return (
    <>
      {error && (
        <Alert
          type="error"
          showIcon
          message="Не удалось загрузить заявки партнёров"
          description={error}
          action={
            <Button size="small" onClick={onReload}>
              Повторить
            </Button>
          }
          style={{ marginBottom: 12 }}
        />
      )}
      <Table<PendingPartner>
        rowKey="partner_id"
        columns={columns}
        dataSource={items}
        loading={loading}
        pagination={false}
        size="middle"
        scroll={{ x: 760 }}
        locale={{
          emptyText: loading ? "Загрузка…" : "Заявок партнёров на модерации нет",
        }}
      />
      <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginTop: 8 }}>
        API-ключ партнёра показывается один раз — сразу после одобрения, если
        сервер возвращает его в ответе. После перезагрузки страницы модалка не
        открывается.
      </Typography.Paragraph>
      <ReasonModal
        open={Boolean(action)}
        title={
          action?.type === "approve"
            ? `Одобрить партнёра ${action.record.name}?`
            : `Отклонить заявку ${action?.record.name ?? ""}?`
        }
        description={
          action
            ? `Партнёр #${action.record.partner_id}. ${
                action.type === "approve"
                  ? "Партнёр перейдёт в статус «Активен»."
                  : "Партнёр получит статус «Отклонён»."
              }`
            : undefined
        }
        label={
          action?.type === "approve"
            ? "Комментарий (необязательно)"
            : "Причина отклонения"
        }
        placeholder={
          action?.type === "approve"
            ? "Например, договор подписан"
            : "Например, не указан ИНН"
        }
        required={action?.type === "reject"}
        confirmText={action?.type === "approve" ? "Одобрить" : "Отклонить"}
        danger={action?.type === "reject"}
        loading={actionLoading}
        error={actionError}
        onCancel={() => {
          if (!actionLoading) {
            setAction(null);
            setActionError(null);
          }
        }}
        onConfirm={(value) => void handleConfirm(value)}
      />
      <ApiKeyModal
        open={Boolean(keyState)}
        partnerName={keyState?.partnerName}
        apiKey={keyState?.key ?? null}
        onClose={() => setKeyState(null)}
      />
    </>
  );
}
