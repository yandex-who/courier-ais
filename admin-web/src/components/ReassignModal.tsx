import { useEffect, useState } from "react";
import { Alert, App, AutoComplete, Form, Input, Modal, Typography } from "antd";
import { reassignOrder } from "../api/admin";

type ReassignModalProps = {
  open: boolean;
  orderId: number | null;
  courierSuggestions?: number[];
  onCancel: () => void;
  onSuccess: () => void;
};

/**
 * Ручное переназначение заказа: ID профиля курьера (core.couriers.id) + причина.
 * Справочника курьеров в API панели пока нет, поэтому поле — ввод с подсказками
 * из уже известных ID (например, из проблемных заказов).
 */
export function ReassignModal({
  open,
  orderId,
  courierSuggestions = [],
  onCancel,
  onSuccess,
}: ReassignModalProps) {
  const { message } = App.useApp();
  const [courierId, setCourierId] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (open) {
      setCourierId("");
      setReason("");
      setError(null);
      setLoading(false);
    }
  }, [open]);

  const handleOk = async () => {
    setError(null);
    if (!orderId) {
      setError("Не выбран заказ");
      return;
    }
    const normalized = courierId.trim();
    if (!/^\d+$/.test(normalized) || Number(normalized) <= 0) {
      setError("Укажите положительный целочисленный ID курьера");
      return;
    }
    if (!reason.trim()) {
      setError("Укажите причину переназначения");
      return;
    }

    setLoading(true);
    try {
      const res = await reassignOrder(orderId, Number(normalized), reason.trim());
      message.success(`Заказ №${res.order_id} переназначен курьеру #${res.courier_id}`);
      onSuccess();
    } catch (e) {
      const text = e instanceof Error ? e.message : "Не удалось переназначить заказ";
      setError(text);
      message.error(text);
    } finally {
      setLoading(false);
    }
  };

  return (
    <Modal
      open={open}
      title={`Переназначить заказ${orderId ? ` №${orderId}` : ""}`}
      okText="Переназначить"
      cancelText="Отмена"
      confirmLoading={loading}
      maskClosable={!loading}
      onOk={() => void handleOk()}
      onCancel={() => {
        if (!loading) onCancel();
      }}
    >
      {error && (
        <Alert
          type="error"
          showIcon
          message={error}
          style={{ marginBottom: 12 }}
        />
      )}
      <Form layout="vertical">
        <Form.Item
          label="Курьер (ID профиля core.couriers)"
          required
          extra="Номер профиля курьера, не users.id. Доступен только для статусов «Создан» и «Назначен»."
        >
          <AutoComplete
            value={courierId}
            onChange={(value) => setCourierId(String(value ?? ""))}
            options={courierSuggestions.map((id) => ({
              value: String(id),
              label: `Курьер #${id}`,
            }))}
            placeholder="Например, 12"
            filterOption={(input, option) =>
              String(option?.value ?? "").includes(input.trim())
            }
          />
        </Form.Item>
        <Form.Item label="Причина" required>
          <Input.TextArea
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Например, курьер не выходит на связь"
            rows={3}
            maxLength={500}
            showCount
          />
        </Form.Item>
      </Form>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        После ручного переназначения автоназначение не будет менять курьера
        у этого заказа.
      </Typography.Text>
    </Modal>
  );
}
