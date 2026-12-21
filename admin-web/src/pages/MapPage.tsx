import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Row,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import type { TableColumnsType } from "antd";
import {
  EnvironmentOutlined,
  ReloadOutlined,
  AimOutlined,
} from "@ant-design/icons";
import { fetchAdminOrders, fetchOrder } from "../api/admin";
import type { AdminOrderListItem, OrderResponse, OrderStatus } from "../api/types";
import { StatusTag } from "../components/StatusTag";
import { YandexOrderMap } from "../components/YandexOrderMap";
import { useOrderPosition } from "../hooks/useOrderPosition";
import { useOrderRoute } from "../hooks/useOrderRoute";
import { formatCoords, formatDateTimeShort } from "../utils/format";
import { routeSummary } from "../utils/route";

const ACTIVE_STATUSES: OrderStatus[] = ["assigned", "picked_up", "in_transit"];
const POLL_INTERVAL_MS = 10_000;

type ConnectionLabel = {
  tagClass: string;
  text: string;
};

function describePositionConnection(
  connection: ReturnType<typeof useOrderPosition>["connection"],
  error: string | null,
): ConnectionLabel {
  switch (connection) {
    case "live":
      return { tagClass: "mono-tag mono-tag--solid", text: "Позиция онлайн" };
    case "waiting":
      return { tagClass: "mono-tag", text: "Ожидание координат" };
    case "connecting":
      return { tagClass: "mono-tag", text: "Подключение…" };
    case "closed":
      return { tagClass: "mono-tag mono-tag--muted", text: "Заказ завершён" };
    case "error":
      return {
        tagClass: "mono-tag mono-tag--solid",
        text: error || "Нет доступа к позиции",
      };
    default:
      return { tagClass: "mono-tag", text: "Не подключено" };
  }
}

export function MapPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();

  const selectedIdRaw = Number(searchParams.get("order"));
  const selectedId =
    Number.isInteger(selectedIdRaw) && selectedIdRaw > 0 ? selectedIdRaw : null;

  const [orders, setOrders] = useState<AdminOrderListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);

  const [selectedOrder, setSelectedOrder] = useState<OrderResponse | null>(null);
  const [selectedLoading, setSelectedLoading] = useState(false);
  const [selectedError, setSelectedError] = useState<string | null>(null);

  // Список активных заказов обновляется каждые 10 секунд.
  useEffect(() => {
    let stopped = false;
    let inFlight = false;

    const tick = async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const responses = await Promise.all(
          ACTIVE_STATUSES.map((status) =>
            fetchAdminOrders({ status, page: 1, page_size: 100 }),
          ),
        );
        if (stopped) return;
        const unique = new Map<number, AdminOrderListItem>();
        for (const response of responses) {
          for (const item of response.items) {
            if (item.courier_id !== null) unique.set(item.id, item);
          }
        }
        const merged = Array.from(unique.values()).sort(
          (a, b) =>
            new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
        );
        setOrders(merged);
        setError(null);
        setLastUpdated(new Date().toISOString());
      } catch (e) {
        if (stopped) return;
        setError(
          e instanceof Error ? e.message : "Не удалось загрузить активные заказы",
        );
      } finally {
        inFlight = false;
        if (!stopped) setLoading(false);
      }
    };

    void tick();
    const timer = window.setInterval(() => void tick(), POLL_INTERVAL_MS);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [reloadKey]);

  useEffect(() => {
    if (!selectedId) {
      setSelectedOrder(null);
      setSelectedError(null);
      setSelectedLoading(false);
      return;
    }
    const controller = new AbortController();
    let cancelled = false;
    setSelectedOrder(null);
    setSelectedLoading(true);
    setSelectedError(null);

    fetchOrder(selectedId, controller.signal)
      .then((order) => {
        if (cancelled) return;
        setSelectedOrder(order);
      })
      .catch((e: unknown) => {
        if (controller.signal.aborted || cancelled) return;
        setSelectedOrder(null);
        setSelectedError(
          e instanceof Error ? e.message : "Не удалось загрузить заказ",
        );
      })
      .finally(() => {
        if (!cancelled) setSelectedLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [selectedId, reloadKey]);

  const selectedIsActive = Boolean(
    selectedOrder &&
      selectedOrder.courier_id !== null &&
      ACTIVE_STATUSES.includes(selectedOrder.status),
  );
  const live = useOrderPosition(selectedId, selectedIsActive);
  const routeState = useOrderRoute(selectedId, Boolean(selectedId), reloadKey);
  const liveTag = describePositionConnection(live.connection, live.error);

  const selectedItem = useMemo(
    () => orders.find((item) => item.id === selectedId) ?? null,
    [orders, selectedId],
  );

  const selectOrder = (id: number) => {
    const next = new URLSearchParams(searchParams);
    next.set("order", String(id));
    setSearchParams(next);
  };

  const openOrderCard = (id: number) => {
    navigate(`/orders/${id}`, {
      state: { from: `${location.pathname}${location.search}` },
    });
  };

  const columns: TableColumnsType<AdminOrderListItem> = [
    {
      title: "Заказ",
      dataIndex: "id",
      width: 90,
      render: (id: number) => (
        <Typography.Link onClick={() => openOrderCard(id)}>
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
      title: "Курьер",
      dataIndex: "courier_id",
      width: 96,
      render: (id: number | null) => (id ? `#${id}` : "—"),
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
      title: "Создан",
      dataIndex: "created_at",
      width: 150,
      render: (value: string) => formatDateTimeShort(value),
    },
    {
      title: "Действия",
      key: "actions",
      width: 190,
      fixed: "right",
      render: (_, record) => (
        <Space size="small" wrap>
          <Button
            size="small"
            type={record.id === selectedId ? "primary" : "default"}
            icon={<AimOutlined />}
            onClick={() => selectOrder(record.id)}
          >
            На карте
          </Button>
          <Button size="small" onClick={() => openOrderCard(record.id)}>
            Карточка
          </Button>
        </Space>
      ),
    },
  ];

  return (
    <div>
      <div className="page-title-row">
        <div>
          <Typography.Title level={3}>Карта курьеров</Typography.Title>
          <Typography.Text type="secondary">
            Активные заказы: список обновляется каждые 10 секунд, позиция
            курьера — по WebSocket
          </Typography.Text>
        </div>
        <Space wrap align="center">
          {lastUpdated && (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              Список обновлён: {formatDateTimeShort(lastUpdated)}
            </Typography.Text>
          )}
          <Button
            icon={<ReloadOutlined />}
            onClick={() => setReloadKey((k) => k + 1)}
            loading={loading && orders.length > 0}
          >
            Обновить
          </Button>
        </Space>
      </div>

      {error && (
        <Alert
          type="error"
          showIcon
          message="Не удалось загрузить список активных заказов"
          description={error}
          action={
            <Button size="small" onClick={() => setReloadKey((k) => k + 1)}>
              Повторить
            </Button>
          }
          style={{ marginBottom: 16 }}
        />
      )}

      <Row gutter={[16, 16]}>
        <Col xs={24} xl={11}>
          <Card
            title={`Активные заказы с курьером (${orders.length})`}
            extra={
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                до 100 на статус
              </Typography.Text>
            }
          >
            <Table<AdminOrderListItem>
              rowKey="id"
              columns={columns}
              dataSource={orders}
              loading={loading}
              pagination={orders.length > 8 ? { pageSize: 8, showSizeChanger: false } : false}
              size="small"
              scroll={{ x: 850 }}
              rowClassName={(record) =>
                record.id === selectedId ? "map-row-selected" : ""
              }
              locale={{
                emptyText: loading
                  ? "Загрузка…"
                  : "Нет активных заказов с назначенным курьером",
              }}
            />
          </Card>
        </Col>

        <Col xs={24} xl={13}>
          <Card
            title={
              <Space size="small">
                <EnvironmentOutlined />
                <span>
                  {selectedId
                    ? `Карта заказа №${selectedId}`
                    : "Карта курьера"}
                </span>
              </Space>
            }
            extra={
              selectedId ? (
                <Tag className={liveTag.tagClass}>{liveTag.text}</Tag>
              ) : undefined
            }
          >
            {!selectedId ? (
              <Empty
                description="Выберите активный заказ слева, чтобы увидеть маршрут и положение курьера"
                style={{ padding: "48px 0" }}
              />
            ) : selectedError ? (
              <Alert
                type="error"
                showIcon
                message="Не удалось загрузить заказ для карты"
                description={selectedError}
              />
            ) : selectedLoading && !selectedOrder ? (
              <div className="fullscreen-center" style={{ minHeight: 480 }}>
                <Typography.Text type="secondary">Загрузка заказа…</Typography.Text>
              </div>
            ) : selectedOrder ? (
              <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                <Space wrap size="small">
                  <StatusTag status={selectedOrder.status} />
                  {selectedOrder.courier_id ? (
                    <Tag className="mono-tag mono-tag--solid">
                      Курьер #{selectedOrder.courier_id}
                    </Tag>
                  ) : (
                    <Tag className="mono-tag">Курьер не назначен</Tag>
                  )}
                  {selectedItem && (
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      Получатель: {selectedItem.recipient_name}
                    </Typography.Text>
                  )}
                </Space>

                <div>
                  <Typography.Text strong>Забор: </Typography.Text>
                  {selectedOrder.pickup.text}
                  <div className="muted">
                    {formatCoords(selectedOrder.pickup.lat, selectedOrder.pickup.lon)}
                  </div>
                  <div style={{ marginTop: 6 }}>
                    <Typography.Text strong>Доставка: </Typography.Text>
                    {selectedOrder.dropoff.text}
                    <div className="muted">
                      {formatCoords(
                        selectedOrder.dropoff.lat,
                        selectedOrder.dropoff.lon,
                      )}
                    </div>
                  </div>
                </div>

                <YandexOrderMap
                  orderId={selectedOrder.id}
                  pickup={selectedOrder.pickup}
                  dropoff={selectedOrder.dropoff}
                  courier={live.position}
                  route={routeState.route}
                  height={430}
                  onOpenOrder={openOrderCard}
                />

                {routeState.route ? (
                  <Typography.Text style={{ fontSize: 12 }}>
                    {routeSummary(routeState.route)}
                  </Typography.Text>
                ) : routeState.loading ? (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    Загружаем маршрут из dispatch…
                  </Typography.Text>
                ) : null}

                {routeState.error && (
                  <Alert
                    type="warning"
                    showIcon
                    message="Маршрут из dispatch недоступен"
                    description={`${routeState.error}. Показана схематичная прямая.`}
                  />
                )}

                {live.position ? (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    Курьер: {formatCoords(live.position.lat, live.position.lon)} ·
                    запись от {formatDateTimeShort(live.position.recorded_at)}
                  </Typography.Text>
                ) : selectedIsActive ? (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    Ждём координаты курьера через WebSocket /ws/orders/
                    {selectedOrder.id}/position…
                  </Typography.Text>
                ) : (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    Онлайн-позиция недоступна: заказ завершён или курьер не
                    назначен. Показаны адреса маршрута.
                  </Typography.Text>
                )}

                {live.connection === "error" && live.error && (
                  <Alert type="warning" showIcon message={live.error} />
                )}

                <Typography.Paragraph
                  type="secondary"
                  style={{ fontSize: 12, marginBottom: 0 }}
                >
                  Нажмите на маркер курьера, забора или доставки на карте —{" "}
                  откроется карточка заказа. Общего REST-эндпойнта со всеми
                  курьерами в API пока нет, поэтому карта строится по выбранному
                  заказу; при отсутствии ключа Яндекс.Карт используется SVG-схема.
                </Typography.Paragraph>
              </Space>
            ) : null}
          </Card>
        </Col>
      </Row>
    </div>
  );
}
