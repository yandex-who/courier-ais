import { useEffect, useState } from "react";
import { Alert, App, Form, Input, Modal, Typography } from "antd";
import { cancelOrder } from "../api/admin";

type CancelOrderModalProps = {
  open: boolean;
  orderId: number | null;
  onCancel: () => void;
  onSuccess: () => void;
};

export function CancelOrderModal({
  open,
  orderId,
  onCancel,
  onSuccess,
}: CancelOrderModalProps) {
  const { message } = App.useApp();
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (open) {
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
    if (!reason.trim()) {
      setError("Укажите причину отмены");
      return;
    }
    setLoading(true);
    try {
      await cancelOrder(orderId, reason.trim());
      message.success(`Заказ №${orderId} отменён`);
      onSuccess();
    } catch (e) {
      const text = e instanceof Error ? e.message : "Не удалось отменить заказ";
      setError(text);
      message.error(text);
    } finally {
      setLoading(false);
    }
  };

  return (
    <Modal
      open={open}
      title={`Отменить заказ${orderId ? ` №${orderId}` : ""}`}
      okText="Отменить заказ"
      okButtonProps={{ danger: true }}
      cancelText="Не отменять"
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
      <Typography.Paragraph type="secondary">
        Отмена возможна для любого статуса, кроме «Доставлен». Причина
        сохранится в истории заказа.
      </Typography.Paragraph>
      <Form layout="vertical">
        <Form.Item label="Причина отмены" required>
          <Input.TextArea
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Например, клиент передумал"
            rows={3}
            maxLength={500}
            showCount
            autoFocus
          />
        </Form.Item>
      </Form>
    </Modal>
  );
}
