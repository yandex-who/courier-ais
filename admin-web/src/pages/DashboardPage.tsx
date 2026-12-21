import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Alert,
  Button,
  Card,
  Col,
  Row,
  Select,
  Space,
  Statistic,
  Table,
  Tag,
  Tooltip,
  Typography,
} from "antd";
import type { TableColumnsType } from "antd";
import {
  ReloadOutlined,
  SwapOutlined,
  StopOutlined,
  FieldTimeOutlined,
} from "@ant-design/icons";
import { fetchDashboard, fetchProblematicOrders } from "../api/admin";
import type { DashboardResponse, ProblematicOrder } from "../api/types";
import { CancelOrderModal } from "../components/CancelOrderModal";
import { ReassignModal } from "../components/ReassignModal";
import { SimpleBar } from "../components/SimpleBar";
import { StatusTag } from "../components/StatusTag";
import { formatAgeMinutes, formatDateTime, formatDateTimeShort, formatMinutes } from "../utils/format";
import { problemReasonLabel } from "../utils/labels";

const REFRESH_OPTIONS = [
  { value: 30, label: "Каждые 30 с" },
  { value: 60, label: "Каждые 60 с" },
];

export function DashboardPage() {
  const navigate = useNavigate();
  const [dashboard, setDashboard] = useState<DashboardResponse | null>(null);
  const [problematic, setProblematic] = useState<ProblematicOrder[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [intervalSec, setIntervalSec] = useState(30);

  const [reassignOrderId, setReassignOrderId] = useState<number | null>(null);
  const [cancelOrderId, setCancelOrderId] = useState<number | null>(null);

  const reload = useCallback(() => setReloadKey((k) => k + 1), []);

  useEffect(() => {
    let stopped = false;
    let inFlight = false;

    const tick = async (silent: boolean) => {
      if (inFlight) return;
      inFlight = true;
      if (!silent) setRefreshing(true);
      try {
        const [dash, problem] = await Promise.all([
          fetchDashboard(),
          fetchProblematicOrders(),
        ]);
        if (stopped) return;
        setDashboard(dash);
        setProblematic(problem.items);
        setError(null);
      } catch (e) {
        if (stopped) return;
        setError(e instanceof Error ? e.message : "Не удалось загрузить дашборд");
      } finally {
        inFlight = false;
        if (!stopped) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    };

    void tick(false);
    const timer = window.setInterval(() => void tick(true), intervalSec * 1000);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [reloadKey, intervalSec]);

  const courierSuggestions = useMemo(
    () =>
      Array.from(
        new Set(
          problematic
            .map((item) => item.courier_id)
            .filter((id): id is number => typeof id === "number"),
        ),
      ),
    [problematic],
  );

  const ordersMax = Math.max(
    1,
    dashboard?.orders_active ?? 0,
    dashboard?.orders_in_transit ?? 0,
    dashboard?.orders_delivered ?? 0,
  );
  const couriersMax = Math.max(
    1,
    dashboard?.couriers_free ?? 0,
    dashboard?.couriers_busy ?? 0,
    dashboard?.couriers_ending ?? 0,
    dashboard?.couriers_off ?? 0,
  );

  const columns: TableColumnsType<ProblematicOrder> = [
    {
      title: "Заказ",
      dataIndex: "id",
      width: 100,
      render: (id: number) => (
        <Typography.Link
          onClick={() =>
            navigate(`/orders/${id}`, { state: { from: "/dashboard" } })
          }
        >
          №{id}
        </Typography.Link>
      ),
    },
    {
      title: "Статус",
      dataIndex: "status",
      width: 130,
      render: (status: string) => <StatusTag status={status} />,
    },
    {
      title: "Причины",
      dataIndex: "reasons",
      width: 240,
      render: (reasons: string[]) => (
        <Space size={[4, 4]} wrap>
          {reasons.map((reason) => (
            <Tag key={reason} className="mono-tag">
              {problemReasonLabel(reason)}
            </Tag>
          ))}
        </Space>
      ),
    },
    {
      title: "Получатель",
      dataIndex: "recipient_name",
      ellipsis: true,
    },
    {
      title: "Адрес доставки",
      dataIndex: "dropoff_text",
      ellipsis: true,
    },
    {
      title: "Курьер",
      dataIndex: "courier_id",
      width: 100,
      render: (id: number | null) => (id ? `#${id}` : "—"),
    },
    {
      title: "В работе",
      dataIndex: "age_minutes",
      width: 115,
      render: (value: number) => formatAgeMinutes(value),
    },
    {
      title: "Ожидается",
      dataIndex: "expected_at",
      width: 160,
      render: (value: string | null) => formatDateTime(value),
    },
    {
      title: "Действия",
      key: "actions",
      width: 230,
      fixed: "right",
      render: (_, record) => {
        const canReassign =
          record.status === "created" || record.status === "assigned";
        const canCancel =
          record.status !== "delivered" && record.status !== "cancelled";
        return (
          <Space size="small" wrap>
            <Tooltip
              title={
                canReassign
                  ? "Переназначить курьера вручную"
                  : "Переназначение доступно только для «Создан» и «Назначен»"
              }
            >
              <Button
                size="small"
                icon={<SwapOutlined />}
                disabled={!canReassign}
                onClick={() => setReassignOrderId(record.id)}
              >
                Переназначить
              </Button>
            </Tooltip>
            <Tooltip
              title={
                canCancel
                  ? "Отменить заказ с указанием причины"
                  : "Нельзя отменить доставленный или уже отменённый заказ"
              }
            >
              <Button
                size="small"
                danger
                icon={<StopOutlined />}
                disabled={!canCancel}
                onClick={() => setCancelOrderId(record.id)}
              >
                Отменить
              </Button>
            </Tooltip>
          </Space>
        );
      },
    },
  ];

  return (
    <div>
      <div className="page-title-row">
        <div>
          <Typography.Title level={3}>Дашборд</Typography.Title>
          <Typography.Text type="secondary">
            Оперативная сводка по заказам и курьерам (без тестовых заказов)
          </Typography.Text>
        </div>
        <Space wrap align="center">
          {dashboard && (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              Обновлено: {formatDateTimeShort(dashboard.updated_at)}
            </Typography.Text>
          )}
          <Select
            value={intervalSec}
            options={REFRESH_OPTIONS}
            onChange={setIntervalSec}
            style={{ width: 150 }}
            aria-label="Интервал автообновления"
          />
          <Button
            icon={<ReloadOutlined />}
            loading={refreshing}
            onClick={reload}
          >
            Обновить
          </Button>
        </Space>
      </div>

      {error && (
        <Alert
          type="error"
          showIcon
          message="Не удалось обновить данные дашборда"
          description={error}
          action={
            <Button size="small" onClick={reload}>
              Повторить
            </Button>
          }
          style={{ marginBottom: 16 }}
        />
      )}

      {dashboard ? (
        <>
          <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
            <Col xs={12} md={8} lg={6}>
              <Card className="stat-card" loading={false}>
                <Statistic
                  title="Активные заказы"
                  value={dashboard.orders_active}
                  prefix={<SwapOutlined />}
                />
              </Card>
            </Col>
            <Col xs={12} md={8} lg={6}>
              <Card className="stat-card">
                <Statistic
                  title="В пути"
                  value={dashboard.orders_in_transit}
                  prefix={<FieldTimeOutlined />}
                />
              </Card>
            </Col>
            <Col xs={12} md={8} lg={6}>
              <Card className="stat-card">
                <Statistic
                  title="Доставлено"
                  value={dashboard.orders_delivered}
                />
              </Card>
            </Col>
            <Col xs={12} md={8} lg={6}>
              <Card className="stat-card">
                <Statistic
                  title="Проблемные заказы"
                  value={dashboard.problematic_orders}
                />
              </Card>
            </Col>
            <Col xs={12} md={8} lg={6}>
              <Card className="stat-card">
                <Statistic
                  title="Заявок на модерации"
                  value={dashboard.pending_moderation}
                />
              </Card>
            </Col>
            <Col xs={12} md={8} lg={6}>
              <Card className="stat-card">
                <Statistic
                  title="Средняя доставка"
                  value={
                    dashboard.avg_delivery_minutes === null
                      ? "—"
                      : formatMinutes(dashboard.avg_delivery_minutes)
                  }
                />
              </Card>
            </Col>
            <Col xs={12} md={8} lg={6}>
              <Card className="stat-card">
                <Statistic title="Курьеров свободно" value={dashboard.couriers_free} />
              </Card>
            </Col>
            <Col xs={12} md={8} lg={6}>
              <Card className="stat-card">
                <Statistic title="Курьеров занято" value={dashboard.couriers_busy} />
              </Card>
            </Col>
            <Col xs={12} md={8} lg={6}>
              <Card className="stat-card">
                <Statistic title="Заканчивают смену" value={dashboard.couriers_ending} />
              </Card>
            </Col>
          </Row>

          <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
            <Col xs={24} lg={12}>
              <Card title="Заказы по состояниям">
                <SimpleBar
                  label="Активные"
                  value={dashboard.orders_active}
                  max={ordersMax}
                  color="#000000"
                />
                <SimpleBar
                  label="В пути"
                  value={dashboard.orders_in_transit}
                  max={ordersMax}
                  color="#555555"
                />
                <SimpleBar
                  label="Доставлено"
                  value={dashboard.orders_delivered}
                  max={ordersMax}
                  color="#777777"
                />
              </Card>
            </Col>
            <Col xs={24} lg={12}>
              <Card title="Курьеры по сменам">
                <SimpleBar
                  label="Свободны"
                  value={dashboard.couriers_free}
                  max={couriersMax}
                  color="#777777"
                />
                <SimpleBar
                  label="Заняты"
                  value={dashboard.couriers_busy}
                  max={couriersMax}
                  color="#555555"
                />
                <SimpleBar
                  label="Заканчивают смену"
                  value={dashboard.couriers_ending}
                  max={couriersMax}
                  color="#999999"
                />
                <SimpleBar
                  label="Не на смене"
                  value={dashboard.couriers_off}
                  max={couriersMax}
                  color="#dddddd"
                />
                <Typography.Paragraph
                  type="secondary"
                  style={{ fontSize: 12, marginTop: 12, marginBottom: 0 }}
                >
                  Учитываются только активные курьеры; заблокированные не входят
                  в статистику.
                </Typography.Paragraph>
              </Card>
            </Col>
          </Row>
        </>
      ) : loading ? (
        <Card loading />
      ) : (
        !error && (
          <Alert
            type="info"
            showIcon
            message="Данных дашборда пока нет"
            style={{ marginBottom: 16 }}
          />
        )
      )}

      <Card
        title={`Проблемные заказы (${problematic.length})`}
        extra={
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            Просрочка, отсутствие курьера или геопозиции
          </Typography.Text>
        }
      >
        <Table<ProblematicOrder>
          rowKey="id"
          columns={columns}
          dataSource={problematic}
          loading={loading}
          pagination={problematic.length > 10 ? { pageSize: 10, showSizeChanger: false } : false}
          scroll={{ x: 1120 }}
          size="middle"
          locale={{
            emptyText: loading
              ? "Загрузка…"
              : "Проблемных заказов нет — все в работе под контролем",
          }}
        />
      </Card>

      <ReassignModal
        open={reassignOrderId !== null}
        orderId={reassignOrderId}
        courierSuggestions={courierSuggestions}
        onCancel={() => setReassignOrderId(null)}
        onSuccess={() => {
          setReassignOrderId(null);
          reload();
        }}
      />
      <CancelOrderModal
        open={cancelOrderId !== null}
        orderId={cancelOrderId}
        onCancel={() => setCancelOrderId(null)}
        onSuccess={() => {
          setCancelOrderId(null);
          reload();
        }}
      />
    </div>
  );
}
