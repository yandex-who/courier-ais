import { useEffect, useState, type ReactNode } from "react";
import { Alert, Input, Modal, Typography } from "antd";

type ReasonModalProps = {
  open: boolean;
  title: ReactNode;
  description?: ReactNode;
  label?: string;
  placeholder?: string;
  required?: boolean;
  confirmText?: string;
  danger?: boolean;
  loading?: boolean;
  error?: string | null;
  onCancel: () => void;
  onConfirm: (value: string) => void;
};

/**
 * Модалка с полем причины/комментария: используется для отклонения заявок,
 * одобрения с заметкой, блокировки и т.п.
 */
export function ReasonModal({
  open,
  title,
  description,
  label = "Причина",
  placeholder = "Укажите причину",
  required = true,
  confirmText = "Подтвердить",
  danger = false,
  loading = false,
  error = null,
  onCancel,
  onConfirm,
}: ReasonModalProps) {
  const [value, setValue] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setValue("");
      setLocalError(null);
    }
  }, [open]);

  const handleOk = () => {
    const trimmed = value.trim();
    if (required && !trimmed) {
      setLocalError(label ? `Заполните поле «${label}»` : "Заполните поле");
      return;
    }
    setLocalError(null);
    onConfirm(trimmed);
  };

  const shownError = localError ?? error;

  return (
    <Modal
      open={open}
      title={title}
      okText={confirmText}
      cancelText="Отмена"
      confirmLoading={loading}
      okButtonProps={{ danger }}
      maskClosable={!loading}
      onOk={handleOk}
      onCancel={() => {
        if (!loading) onCancel();
      }}
    >
      {description && (
        <Typography.Paragraph type="secondary">{description}</Typography.Paragraph>
      )}
      {shownError && (
        <Alert
          type="error"
          showIcon
          message={shownError}
          style={{ marginBottom: 12 }}
        />
      )}
      <Typography.Text strong>{label}</Typography.Text>
      <Input.TextArea
        style={{ marginTop: 6 }}
        value={value}
        onChange={(e) => {
          setValue(e.target.value);
          if (localError) setLocalError(null);
        }}
        placeholder={placeholder}
        rows={3}
        maxLength={500}
        showCount
        autoFocus
      />
      {!required && (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          Поле необязательно
        </Typography.Text>
      )}
    </Modal>
  );
}
