import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  App,
  Button,
  Card,
  Col,
  DatePicker,
  Row,
  Space,
  Statistic,
  Table,
  Typography,
} from "antd";
import type { TableColumnsType } from "antd";
import { DownloadOutlined, ReloadOutlined } from "@ant-design/icons";
import dayjs, { type Dayjs } from "dayjs";
import { downloadOrdersCsv, fetchOrdersReport } from "../api/admin";
import { isEndpointUnavailable } from "../api/client";
import type { OrdersReportResponse } from "../api/types";
import { SimpleBar } from "../components/SimpleBar";
import { formatDateTime, formatMinutes } from "../utils/format";
import { ORDER_STATUSES, STATUS_LABELS } from "../utils/labels";

const { RangePicker } = DatePicker;

type StatusRow = { status: string; label: string; count: number };

function defaultRange(): [Dayjs, Dayjs] {
  return [dayjs().startOf("month"), dayjs().endOf("day")];
}

export function ReportsPage() {
  const { message } = App.useApp();
  const [range, setRange] = useState<[Dayjs, Dayjs]>(defaultRange);
  const [report, setReport] = useState<OrdersReportResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [csvLoading, setCsvLoading] = useState(false);
  const [csvError, setCsvError] = useState<string | null>(null);
  const [csvUnavailable, setCsvUnavailable] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  const dateFrom = range[0].format("YYYY-MM-DD");
  const dateTo = range[1].format("YYYY-MM-DD");

  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    setLoading(true);
    setError(null);
    setUnavailable(false);

    fetchOrdersReport(dateFrom, dateTo, controller.signal)
      .then((res) => {
        if (cancelled) return;
        setReport(res);
      })
      .catch((e: unknown) => {
        if (controller.signal.aborted || cancelled) return;
        if (isEndpointUnavailable(e)) {
          setUnavailable(true);
          setReport(null);
        } else {
          setError(e instanceof Error ? e.message : "Не удалось загрузить отчёт");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [dateFrom, dateTo, reloadKey]);

  const handleDownloadCsv = useCallback(async () => {
    setCsvLoading(true);
    setCsvError(null);
    setCsvUnavailable(false);
    try {
      const { blob, filename } = await downloadOrdersCsv(dateFrom, dateTo);
      const fallbackName = `orders_report_${dateFrom}_${dateTo}.csv`;
      const safeName = filename || fallbackName;
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = safeName;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      message.success(`Файл ${safeName} скачан`);
    } catch (e) {
      if (isEndpointUnavailable(e)) {
        setCsvUnavailable(true);
      } else {
        const text =
          e instanceof Error ? e.message : "Не удалось скачать CSV";
        setCsvError(text);
        message.error(text);
      }
    } finally {
      setCsvLoading(false);
    }
  }, [dateFrom, dateTo, message]);

  const statusRows: StatusRow[] = ORDER_STATUSES.map((status) => ({
    status,
    label: STATUS_LABELS[status],
    count: report?.by_status?.[status] ?? 0,
  }));
  // Неизвестные статусы из ответа тоже покажем, чтобы не терять данные.
  for (const [status, count] of Object.entries(report?.by_status ?? {})) {
    if (!(ORDER_STATUSES as string[]).includes(status)) {
      statusRows.push({
        status,
        label: STATUS_LABELS[status as keyof typeof STATUS_LABELS] ?? status,
        count,
      });
    }
  }
  const maxByStatus = Math.max(1, ...statusRows.map((r) => r.count));

  const columns: TableColumnsType<StatusRow> = [
    {
      title: "Статус",
      dataIndex: "label",
      render: (label: string, row) => (
        <Space>
          <span>{label}</span>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {row.status}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: "Заказов",
      dataIndex: "count",
      width: 140,
      align: "right",
    },
  ];

  return (
    <div>
      <div className="page-title-row">
        <div>
          <Typography.Title level={3}>Отчёты</Typography.Title>
          <Typography.Text type="secondary">
            Агрегаты и CSV-выгрузка по заказам за период (без тестовых)
          </Typography.Text>
        </div>
        <Space wrap align="center">
          <RangePicker
            value={range}
            allowClear={false}
            format="DD.MM.YYYY"
            onChange={(values) => {
              if (values?.[0] && values?.[1]) {
                setRange([values[0], values[1]]);
              }
            }}
          />
          <Button
            icon={<ReloadOutlined />}
            onClick={() => setReloadKey((k) => k + 1)}
            loading={loading}
          >
            Обновить
          </Button>
          <Button
            type="primary"
            icon={<DownloadOutlined />}
            loading={csvLoading}
            onClick={() => void handleDownloadCsv()}
          >
            Скачать CSV
          </Button>
        </Space>
      </div>

      {unavailable && (
        <Alert
          type="warning"
          showIcon
          message="Отчёты пока недоступны на сервере"
          description="Эндпойнт /v1/reports/orders не найден. Панель продолжает работать; как только модуль отчётов будет развёрнут, данные появятся здесь."
          action={
            <Button size="small" onClick={() => setReloadKey((k) => k + 1)}>
              Повторить
            </Button>
          }
          style={{ marginBottom: 16 }}
        />
      )}

      {error && (
        <Alert
          type="error"
          showIcon
          message="Не удалось сформировать отчёт"
          description={error}
          action={
            <Button size="small" onClick={() => setReloadKey((k) => k + 1)}>
              Повторить
            </Button>
          }
          style={{ marginBottom: 16 }}
        />
      )}

      {csvUnavailable && (
        <Alert
          type="warning"
          showIcon
          message="Выгрузка CSV пока недоступна"
          description="Эндпойнт /v1/reports/orders/csv не найден на сервере."
          closable
          onClose={() => setCsvUnavailable(false)}
          style={{ marginBottom: 16 }}
        />
      )}
      {csvError && (
        <Alert
          type="error"
          showIcon
          message="Не удалось скачать CSV"
          description={csvError}
          closable
          onClose={() => setCsvError(null)}
          style={{ marginBottom: 16 }}
        />
      )}

      {report ? (
        <>
          <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
            <Col xs={12} md={8} lg={4}>
              <Card className="stat-card">
                <Statistic title="Всего заказов" value={report.total_orders} />
              </Card>
            </Col>
            <Col xs={12} md={8} lg={5}>
              <Card className="stat-card">
                <Statistic
                  title="В работе"
                  value={report.in_progress}
                />
              </Card>
            </Col>
            <Col xs={12} md={8} lg={5}>
              <Card className="stat-card">
                <Statistic
                  title="Доставлено"
                  value={report.delivered}
                />
              </Card>
            </Col>
            <Col xs={12} md={8} lg={5}>
              <Card className="stat-card">
                <Statistic
                  title="Отменено"
                  value={report.cancelled}
                />
              </Card>
            </Col>
            <Col xs={24} md={8} lg={5}>
              <Card className="stat-card">
                <Statistic
                  title="Средняя доставка"
                  value={
                    report.avg_delivery_minutes === null
                      ? "—"
                      : formatMinutes(report.avg_delivery_minutes)
                  }
                />
              </Card>
            </Col>
          </Row>

          <Row gutter={[16, 16]}>
            <Col xs={24} lg={13}>
              <Card
                title="Заказы по статусам"
                extra={
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {report.date_from} — {report.date_to}
                  </Typography.Text>
                }
              >
                {statusRows.map((row) => (
                  <SimpleBar
                    key={row.status}
                    label={row.label}
                    value={row.count}
                    max={maxByStatus}
                    color={
                      row.status === "delivered" || row.status === "cancelled"
                        ? "#777777"
                        : "#000000"
                    }
                  />
                ))}
              </Card>
            </Col>
            <Col xs={24} lg={11}>
              <Card title="Таблица по статусам">
                <Table<StatusRow>
                  rowKey="status"
                  columns={columns}
                  dataSource={statusRows}
                  pagination={false}
                  size="small"
                />
                <Typography.Paragraph
                  type="secondary"
                  style={{ fontSize: 12, marginTop: 12, marginBottom: 0 }}
                >
                  Сформировано: {formatDateTime(report.generated_at)}. В отчёт
                  попадают только не-тестовые заказы, созданные в выбранном
                  периоде (обе даты включительно).
                </Typography.Paragraph>
              </Card>
            </Col>
          </Row>
        </>
      ) : loading ? (
        <Row gutter={[16, 16]}>
          <Col xs={24} lg={12}>
            <Card loading />
          </Col>
          <Col xs={24} lg={12}>
            <Card loading />
          </Col>
        </Row>
      ) : (
        !unavailable &&
        !error && (
          <Card>
            <Typography.Text type="secondary">
              Выберите период и обновите отчёт.
            </Typography.Text>
          </Card>
        )
      )}
    </div>
  );
}
