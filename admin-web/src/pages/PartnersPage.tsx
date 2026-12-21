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
import { KeyOutlined, ReloadOutlined } from "@ant-design/icons";
import {
  blockPartner,
  reissuePartnerApiKey,
  unblockPartner,
} from "../api/admin";
import { isEndpointUnavailable } from "../api/client";
import type { PartnerModerationResponse } from "../api/types";
import { PartnerApplicationsTable } from "../components/ApplicationsTables";
import { ApiKeyModal } from "../components/ApiKeyModal";
import { usePendingPartners } from "../hooks/useModeration";

function extractApiKey(res: PartnerModerationResponse): string | null {
  const value = res.api_key ?? res.api_key_plain ?? res.key;
  return typeof value === "string" && value.length > 0 ? value : null;
}

export function PartnersPage() {
  const { message } = App.useApp();
  const partners = usePendingPartners();

  const [partnerId, setPartnerId] = useState<number | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState<"block" | "unblock" | null>(null);
  const [toolError, setToolError] = useState<string | null>(null);
  const [lastResult, setLastResult] = useState<string | null>(null);

  const [keyPartnerId, setKeyPartnerId] = useState<number | null>(null);
  const [keyBusy, setKeyBusy] = useState(false);
  const [keyError, setKeyError] = useState<string | null>(null);
  const [keyUnavailable, setKeyUnavailable] = useState(false);
  const [keyState, setKeyState] = useState<{ partnerName: string; key: string } | null>(
    null,
  );

  const handleBlock = async () => {
    if (!partnerId || !reason.trim()) return;
    setBusy("block");
    setToolError(null);
    setLastResult(null);
    try {
      const res = await blockPartner(partnerId, reason.trim());
      setLastResult(`Партнёр #${res.partner_id} заблокирован (статус: ${res.partner_status}).`);
      message.success(`Партнёр #${res.partner_id} заблокирован`);
    } catch (e) {
      const text = e instanceof Error ? e.message : "Не удалось заблокировать партнёра";
      setToolError(text);
      message.error(text);
    } finally {
      setBusy(null);
    }
  };

  const handleUnblock = async () => {
    if (!partnerId) return;
    setBusy("unblock");
    setToolError(null);
    setLastResult(null);
    try {
      const res = await unblockPartner(partnerId, reason.trim() || undefined);
      setLastResult(`Партнёр #${res.partner_id} разблокирован (статус: ${res.partner_status}).`);
      message.success(`Партнёр #${res.partner_id} разблокирован`);
    } catch (e) {
      const text = e instanceof Error ? e.message : "Не удалось разблокировать партнёра";
      setToolError(text);
      message.error(text);
    } finally {
      setBusy(null);
    }
  };

  const handleReissueKey = async () => {
    if (!keyPartnerId) return;
    setKeyBusy(true);
    setKeyError(null);
    setKeyUnavailable(false);
    try {
      const res = await reissuePartnerApiKey(keyPartnerId);
      const key = extractApiKey(res);
      if (key) {
        setKeyState({ partnerName: `#${keyPartnerId}`, key });
        message.success(`API-ключ партнёра #${keyPartnerId} перевыпущен`);
      } else {
        const text = "Сервер не вернул новый API-ключ в ответе";
        setKeyError(text);
        message.error(text);
      }
    } catch (e) {
      if (isEndpointUnavailable(e)) {
        setKeyUnavailable(true);
      } else {
        const text = e instanceof Error ? e.message : "Не удалось перевыпустить API-ключ";
        setKeyError(text);
        message.error(text);
      }
    } finally {
      setKeyBusy(false);
    }
  };

  const canBlock = Boolean(partnerId) && Boolean(reason.trim()) && busy === null;
  const canUnblock = Boolean(partnerId) && busy === null;

  return (
    <div>
      <div className="page-title-row">
        <div>
          <Typography.Title level={3}>Партнёры</Typography.Title>
          <Typography.Text type="secondary">
            Заявки партнёров, блокировка и API-ключи
          </Typography.Text>
        </div>
        <Button icon={<ReloadOutlined />} onClick={partners.reload}>
          Обновить заявки
        </Button>
      </div>

      <Space direction="vertical" size="middle" style={{ width: "100%" }}>
        <Card title={`Заявки партнёров на модерации (${partners.items.length})`}>
          <PartnerApplicationsTable
            items={partners.items}
            loading={partners.loading}
            error={partners.error}
            onReload={partners.reload}
          />
        </Card>

        <Card title="Блокировка / разблокировка партнёра">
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
                <Typography.Text strong>ID партнёра</Typography.Text>
              </div>
              <InputNumber
                min={1}
                precision={0}
                value={partnerId}
                onChange={(value) => setPartnerId(typeof value === "number" ? value : null)}
                placeholder="Например, 5"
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
              title="Заблокировать партнёра?"
              description={
                partnerId
                  ? `Партнёр #${partnerId}: ${reason.trim() || "причина не указана"}`
                  : "Укажите ID партнёра и причину"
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
              title="Разблокировать партнёра?"
              description={
                partnerId
                  ? `Партнёр #${partnerId} снова станет активным`
                  : "Укажите ID партнёра"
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
            Заблокировать можно только активного партнёра, разблокировать — только
            заблокированного. Справочника всех партнёров в API пока нет.
          </Typography.Paragraph>
        </Card>

        <Card title="API-ключ партнёра">
          {keyError && (
            <Alert
              type="error"
              showIcon
              message={keyError}
              style={{ marginBottom: 12 }}
            />
          )}
          {keyUnavailable && (
            <Alert
              type="warning"
              showIcon
              message="Перевыпуск API-ключа появится после включения модуля партнёров"
              description="Эндпойнт перевыпуска ключа на сервере пока не реализован. Одобрение заявки продолжает работать."
              style={{ marginBottom: 12 }}
            />
          )}
          <Space wrap align="end" size="middle">
            <div>
              <div>
                <Typography.Text strong>ID партнёра</Typography.Text>
              </div>
              <InputNumber
                min={1}
                precision={0}
                value={keyPartnerId}
                onChange={(value) =>
                  setKeyPartnerId(typeof value === "number" ? value : null)
                }
                placeholder="Например, 5"
                style={{ width: 180, marginTop: 6 }}
              />
            </div>
            <Button
              icon={<KeyOutlined />}
              loading={keyBusy}
              disabled={!keyPartnerId}
              onClick={() => void handleReissueKey()}
            >
              Перевыпустить API-ключ
            </Button>
          </Space>
          <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginTop: 12, marginBottom: 0 }}>
            Новый ключ показывается один раз после перевыпуска и не сохраняется
            в браузере. Если сервер не поддерживает перевыпуск, появится
            подсказка вместо ошибки.
          </Typography.Paragraph>
        </Card>
      </Space>

      <ApiKeyModal
        open={Boolean(keyState)}
        partnerName={keyState?.partnerName}
        apiKey={keyState?.key ?? null}
        onClose={() => setKeyState(null)}
      />
    </div>
  );
}
