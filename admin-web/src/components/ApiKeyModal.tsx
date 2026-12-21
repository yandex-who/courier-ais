import { Alert, App, Button, Input, Modal, Space, Typography } from "antd";
import { CopyOutlined } from "@ant-design/icons";

type ApiKeyModalProps = {
  open: boolean;
  partnerName?: string;
  apiKey: string | null;
  onClose: () => void;
};

/**
 * Показывает API-ключ партнёра один раз — сразу после выдачи/перевыпуска.
 * Ключ не пишется в localStorage: после закрытия или перезагрузки страницы
 * модалка больше не откроется.
 */
export function ApiKeyModal({ open, partnerName, apiKey, onClose }: ApiKeyModalProps) {
  const { message } = App.useApp();

  const copy = async () => {
    if (!apiKey) return;
    try {
      await navigator.clipboard.writeText(apiKey);
      message.success("API-ключ скопирован");
    } catch {
      message.error("Не удалось скопировать — выделите ключ вручную");
    }
  };

  return (
    <Modal
      open={open && Boolean(apiKey)}
      title={`API-ключ партнёра${partnerName ? `: ${partnerName}` : ""}`}
      closable
      maskClosable={false}
      footer={
        <Button type="primary" onClick={onClose}>
          Я сохранил ключ
        </Button>
      }
      onCancel={onClose}
    >
      <Alert
        type="warning"
        showIcon
        message="Ключ показывается один раз"
        description="Сохраните его сейчас: после закрытия окна или перезагрузки страницы ключ повторно не отображается."
        style={{ marginBottom: 16 }}
      />
      <Space.Compact style={{ width: "100%" }}>
        <Input value={apiKey ?? ""} readOnly aria-label="API-ключ партнёра" />
        <Button icon={<CopyOutlined />} onClick={() => void copy()}>
          Копировать
        </Button>
      </Space.Compact>
      <Typography.Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
        Передайте ключ партнёру по защищённому каналу.
      </Typography.Paragraph>
    </Modal>
  );
}
