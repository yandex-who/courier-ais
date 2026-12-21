import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Empty,
  List,
  Row,
  Space,
  Spin,
  Tag,
  Timeline,
  Typography,
} from "antd";
import {
  ArrowLeftOutlined,
  EnvironmentOutlined,
  ReloadOutlined,
  StopOutlined,
  SwapOutlined,
} from "@ant-design/icons";
import {
  fetchNotifications,
  fetchOrder,
  fetchOrderHistory,
} from "../api/admin";
import type {
  NotificationItem,
  OrderHistoryItem,
  OrderResponse,
  OrderStatus,
} from "../api/types";
import { CancelOrderModal } from "../components/CancelOrderModal";
import { ReassignModal } from "../components/ReassignModal";
import { RouteMiniMap } from "../components/RouteMiniMap";
import { StatusTag } from "../components/StatusTag";
import { useOrderPosition, type PositionConnection } from "../hooks/useOrderPosition";
import { useOrderRoute } from "../hooks/useOrderRoute";
import {
  formatCoords,
  formatDateTime,
  formatDateTimeShort,
  formatRub,
} from "../utils/format";
import { initiatorLabel, orderStatusLabel } from "../utils/labels";
import { routeSummary } from "../utils/route";

const ACTIVE_TRACKING_STATUSES: OrderStatus[] = [
  "assigned",
  "picked_up",
  "in_transit",
];

const PARCEL_SIZE_LABELS: Record<string, string> = {
  S: "S — малая",
  M: "M — средняя",
  L: "L — большая",
};

function connectionLabel(
  connection: PositionConnection,
  error: string | null,
): { tagClass: string; text: string } {
  switch (connection) {
    case "live":
      return { tagClass: "mono-tag mono-tag--solid", text: "Онлайн" };
    case "waiting":
      return { tagClass: "mono-tag", text: "Ожидание координат" };
    case "connecting":
      return { tagClass: "mono-tag", text: "Подключение…" };
    case "closed":
      return { tagClass: "mono-tag mono-tag--muted", text: "Заказ завершён" };
    case "error":
      return {
        tagClass: "mono-tag mono-tag--solid",
        text: error || "Нет доступа к треку",
      };
    default:
      return { tagClass: "mono-tag", text: "Не подключено" };
  }
}

type LocationState = { from?: string } | null;

export function OrderCardPage() {
  const { orderId: orderIdParam } = useParams<{ orderId: string }>();
  const orderId = Number(orderIdParam);
  const validOrderId = Number.isInteger(orderId) && orderId > 0;
  const navigate = useNavigate();
  const location = useLocation();
  const backTo = (location.state as LocationState)?.from || "/orders";

  const [order, setOrder] = useState<OrderResponse | null>(null);
  const [history, setHistory] = useState<OrderHistoryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [notifLoading, setNotifLoading] = useState(true);
  const [notifError, setNotifError] = useState<string | null>(null);

  const [reassignOpen, setReassignOpen] = useState(false);
  const [cancelOpen, setCancelOpen] = useState(false);

  useEffect(() => {
    if (!validOrderId) {
      setError("Некорректный номер заказа");
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    let cancelled = false;
    setLoading(true);
    setError(null);
    setNotifLoading(true);
    setNotifError(null);

    Promise.all([
      fetchOrder(orderId, controller.signal),
      fetchOrderHistory(orderId, controller.signal),
    ])
      .then(([orderRes, historyRes]) => {
        if (cancelled) return;
        setOrder(orderRes);
        setHistory(historyRes.items);
      })
      .catch((e: unknown) => {
        if (controller.signal.aborted || cancelled) return;
        setError(e instanceof Error ? e.message : "Не удалось загрузить заказ");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    fetchNotifications(100, controller.signal)
      .then((res) => {
        if (cancelled) return;
        setNotifications(res.items.filter((item) => item.order_id === orderId));
      })
      .catch((e: unknown) => {
        if (controller.signal.aborted || cancelled) return;
        setNotifError(
          e instanceof Error ? e.message : "Не удалось загрузить уведомления",
        );
      })
      .finally(() => {
        if (!cancelled) setNotifLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [orderId, validOrderId, reloadKey]);

  const trackingEnabled = Boolean(
    order &&
      order.courier_id !== null &&
      ACTIVE_TRACKING_STATUSES.includes(order.status),
  );
  const live = useOrderPosition(validOrderId ? orderId : null, trackingEnabled);
  const routeState = useOrderRoute(validOrderId ? orderId : null, true, reloadKey);

  const courierSuggestions = useMemo(
    () => (order?.courier_id ? [order.courier_id] : []),
    [order?.courier_id],
  );

  const canReassign =
    order?.status === "created" || order?.status === "assigned";
  const canCancel =
    Boolean(order) &&
    order?.status !== "delivered" &&
    order?.status !== "cancelled";

  const connection = connectionLabel(live.connection, live.error);

  return (
    <div>
      <div className="page-title-row">
        <Space align="center" wrap>
          <Button
            icon={<ArrowLeftOutlined />}
            onClick={() => navigate(backTo)}
          >
            К списку
          </Button>
          <Typography.Title level={3}>
            Заказ {validOrderId ? `№${orderId}` : ""}
          </Typography.Title>
          {order && <StatusTag status={order.status} />}
          {order?.is_test && <Tag className="mono-tag mono-tag--muted">Тестовый</Tag>}
        </Space>
        <Space wrap>
          <Button
            icon={<ReloadOutlined />}
            onClick={() => setReloadKey((k) => k + 1)}
            loading={loading && Boolean(order)}
          >
            Обновить
          </Button>
          <Button
            icon={<SwapOutlined />}
            disabled={!canReassign}
            onClick={() => setReassignOpen(true)}
          >
            Переназначить
          </Button>
          <Button
            danger
            icon={<StopOutlined />}
            disabled={!canCancel}
            onClick={() => setCancelOpen(true)}
          >
            Отменить заказ
          </Button>
        </Space>
      </div>

      {error && (
        <Alert
          type="error"
          showIcon
          message="Не удалось открыть карточку заказа"
          description={error}
          action={
            validOrderId ? (
              <Button size="small" onClick={() => setReloadKey((k) => k + 1)}>
                Повторить
              </Button>
            ) : undefined
          }
          style={{ marginBottom: 16 }}
        />
      )}

      {loading && !order ? (
        <Card loading />
      ) : order ? (
        <Row gutter={[16, 16]}>
          <Col xs={24} xl={15}>
            <Space direction="vertical" size="middle" style={{ width: "100%" }}>
              <Card title="Данные заказа">
                <Descriptions
                  bordered
                  size="small"
                  column={{ xs: 1, sm: 2, lg: 2 }}
                >
                  <Descriptions.Item label="Статус">
                    <StatusTag status={order.status} />
                  </Descriptions.Item>
                  <Descriptions.Item label="Стоимость">
                    {formatRub(order.price_rub)}
                  </Descriptions.Item>
                  <Descriptions.Item label="Клиент">
                    {order.client_id ? `Пользователь #${order.client_id}` : "—"}
                  </Descriptions.Item>
                  <Descriptions.Item label="Партнёр">
                    {order.partner_id ? (
                      `Партнёр #${order.partner_id}`
                    ) : (
                      "—"
                    )}
                  </Descriptions.Item>
                  <Descriptions.Item label="Внешний номер">
                    {order.external_id || "—"}
                  </Descriptions.Item>
                  <Descriptions.Item label="Курьер">
                    {order.courier_id
                      ? `Профиль #${order.courier_id}`
                      : "Не назначен"}
                  </Descriptions.Item>
                  <Descriptions.Item label="Создан">
                    {formatDateTime(order.created_at)}
                  </Descriptions.Item>
                  <Descriptions.Item label="Обновлён">
                    {formatDateTime(order.updated_at)}
                  </Descriptions.Item>
                  <Descriptions.Item label="Ожидаемое время">
                    {formatDateTime(order.expected_at)}
                  </Descriptions.Item>
                  <Descriptions.Item label="Автоназначение">
                    {order.auto_assign_disabled ? (
                      <Tag className="mono-tag mono-tag--solid">Отключено вручную</Tag>
                    ) : (
                      <Tag className="mono-tag">Включено</Tag>
                    )}
                  </Descriptions.Item>
                  <Descriptions.Item label="Комментарий" span={2}>
                    {order.comment || "—"}
                  </Descriptions.Item>
                </Descriptions>
              </Card>

              <Card title="Получатель и посылка">
                <Row gutter={[16, 16]}>
                  <Col xs={24} md={12}>
                    <Descriptions bordered size="small" column={1}>
                      <Descriptions.Item label="Получатель">
                        {order.recipient.name}
                      </Descriptions.Item>
                      <Descriptions.Item label="Телефон">
                        {order.recipient.phone}
                      </Descriptions.Item>
                      <Descriptions.Item label="Email">
                        {order.recipient.email || "—"}
                      </Descriptions.Item>
                    </Descriptions>
                  </Col>
                  <Col xs={24} md={12}>
                    <Descriptions bordered size="small" column={1}>
                      <Descriptions.Item label="Вес">
                        {order.parcel.weight_kg} кг
                      </Descriptions.Item>
                      <Descriptions.Item label="Размер">
                        {PARCEL_SIZE_LABELS[order.parcel.size] ??
                          order.parcel.size}
                      </Descriptions.Item>
                      <Descriptions.Item label="Габариты">
                        {order.parcel.length_cm ||
                        order.parcel.width_cm ||
                        order.parcel.height_cm
                          ? `${order.parcel.length_cm ?? "—"} × ${
                              order.parcel.width_cm ?? "—"
                            } × ${order.parcel.height_cm ?? "—"} см`
                          : "—"}
                      </Descriptions.Item>
                      <Descriptions.Item label="Хрупкая">
                        {order.parcel.fragile ? "Да" : "Нет"}
                      </Descriptions.Item>
                    </Descriptions>
                  </Col>
                </Row>
              </Card>

              <Card title="Адреса и участники">
                <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                  <div>
                    <Typography.Text strong>Забор: </Typography.Text>
                    {order.pickup.text}
                    {order.pickup.extra ? `, ${order.pickup.extra}` : ""}
                    <div className="muted">
                      Координаты: {formatCoords(order.pickup.lat, order.pickup.lon)}
                    </div>
                  </div>
                  <div>
                    <Typography.Text strong>Доставка: </Typography.Text>
                    {order.dropoff.text}
                    {order.dropoff.extra ? `, ${order.dropoff.extra}` : ""}
                    <div className="muted">
                      Координаты:{" "}
                      {formatCoords(order.dropoff.lat, order.dropoff.lon)}
                    </div>
                  </div>
                  <Descriptions size="small" column={{ xs: 1, sm: 3 }}>
                    <Descriptions.Item label="Клиент">
                      {order.client_id ? `#${order.client_id}` : "—"}
                    </Descriptions.Item>
                    <Descriptions.Item label="Курьер">
                      {order.courier_id ? `#${order.courier_id}` : "—"}
                    </Descriptions.Item>
                    <Descriptions.Item label="Партнёр">
                      {order.partner_id ? `#${order.partner_id}` : "—"}
                    </Descriptions.Item>
                  </Descriptions>
                </Space>
              </Card>

              <Card
                title="История статусов"
                extra={
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    Записей: {history.length}
                  </Typography.Text>
                }
              >
                {history.length === 0 ? (
                  <Empty description="История статусов пока пуста" />
                ) : (
                  <Timeline
                    items={history.map((item) => ({
                      color:
                        item.to_status === "delivered" ||
                        item.to_status === "cancelled"
                          ? "#777777"
                          : "#000000",
                      children: (
                        <div>
                          <Space wrap size="small">
                            <Typography.Text strong>
                              {orderStatusLabel(item.to_status)}
                            </Typography.Text>
                            {item.from_status && (
                              <Typography.Text type="secondary">
                                из «{orderStatusLabel(item.from_status)}»
                              </Typography.Text>
                            )}
                          </Space>
                          <div className="muted" style={{ marginTop: 2 }}>
                            {formatDateTime(item.created_at)}
                          </div>
                          <div style={{ marginTop: 2 }}>
                            <Typography.Text>
                              Инициатор: {initiatorLabel(item.initiator)}
                              {item.initiator_id
                                ? ` #${item.initiator_id}`
                                : ""}
                            </Typography.Text>
                          </div>
                          {item.reason && (
                            <div style={{ marginTop: 2 }}>
                              <Typography.Text type="secondary">
                                Комментарий: {item.reason}
                              </Typography.Text>
                            </div>
                          )}
                        </div>
                      ),
                    }))}
                  />
                )}
              </Card>
            </Space>
          </Col>

          <Col xs={24} xl={9}>
            <Space direction="vertical" size="middle" style={{ width: "100%" }}>
              <Card
                title={
                  <Space size="small">
                    <EnvironmentOutlined />
                    <span>Схема маршрута</span>
                  </Space>
                }
                extra={
                  <Tag className={connection.tagClass}>{connection.text}</Tag>
                }
              >
                <RouteMiniMap
                  pickup={order.pickup}
                  dropoff={order.dropoff}
                  courier={live.position}
                  route={routeState.route}
                  height={270}
                />
                <div style={{ marginTop: 10 }}>
                  {routeState.route ? (
                    <div style={{ marginBottom: 4 }}>
                      <Typography.Text style={{ fontSize: 12 }}>
                        {routeSummary(routeState.route)}
                      </Typography.Text>
                    </div>
                  ) : routeState.loading ? (
                    <div style={{ marginBottom: 4 }}>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        Загружаем маршрут из dispatch…
                      </Typography.Text>
                    </div>
                  ) : null}
                  {trackingEnabled ? (
                    live.position ? (
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        Курьер:{" "}
                        {formatCoords(live.position.lat, live.position.lon)} ·
                        обновлено{" "}
                        {formatDateTimeShort(live.position.recorded_at)}
                      </Typography.Text>
                    ) : (
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        Ждём свежие координаты курьера через WebSocket…
                      </Typography.Text>
                    )
                  ) : order.status === "delivered" ||
                    order.status === "cancelled" ? (
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      Заказ завершён — онлайн-трек не ведётся.
                    </Typography.Text>
                  ) : (
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      Курьер ещё не назначен — геопозиция появится после
                      назначения.
                    </Typography.Text>
                  )}
                </div>
                {routeState.error && (
                  <Alert
                    type="warning"
                    showIcon
                    message="Маршрут из dispatch недоступен"
                    description={`${routeState.error}. Показана упрощённая схема.`}
                    style={{ marginTop: 10 }}
                  />
                )}
                {live.connection === "error" && live.error && (
                  <Alert
                    type="warning"
                    showIcon
                    message={live.error}
                    style={{ marginTop: 10 }}
                  />
                )}
              </Card>

              <Card
                title="Уведомления по заказу"
                extra={
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    Фильтр ленты /v1/notifications
                  </Typography.Text>
                }
              >
                {notifError && (
                  <Alert
                    type="warning"
                    showIcon
                    message="Лента уведомлений недоступна"
                    description={notifError}
                    style={{ marginBottom: 12 }}
                  />
                )}
                {notifLoading ? (
                  <div className="fullscreen-center" style={{ minHeight: 120 }}>
                    <Spin />
                  </div>
                ) : (
                  <List<NotificationItem>
                    size="small"
                    dataSource={notifications}
                    locale={{
                      emptyText: (
                        <Empty
                          image={Empty.PRESENTED_IMAGE_SIMPLE}
                          description="Уведомлений по этому заказу нет"
                        />
                      ),
                    }}
                    renderItem={(item) => (
                      <List.Item>
                        <List.Item.Meta
                          title={
                            <Space size="small" wrap>
                              <Tag
                                className={`mono-tag ${
                                  item.is_read ? "" : "mono-tag--solid"
                                }`}
                              >
                                {item.is_read ? "Прочитано" : "Новое"}
                              </Tag>
                              <Typography.Text>{item.type}</Typography.Text>
                            </Space>
                          }
                          description={
                            <>
                              <div>{item.text}</div>
                              <div className="muted">
                                {formatDateTime(item.created_at)}
                              </div>
                            </>
                          }
                        />
                      </List.Item>
                    )}
                  />
                )}
                <Typography.Paragraph
                  type="secondary"
                  style={{ fontSize: 12, marginTop: 8, marginBottom: 0 }}
                >
                  Серверная лента уведомлений персональная: здесь показываются
                  записи администратора с этим order_id. Общих уведомлений по
                  заказу в API пока нет.
                </Typography.Paragraph>
              </Card>
            </Space>
          </Col>
        </Row>
      ) : null}

      <ReassignModal
        open={reassignOpen}
        orderId={validOrderId ? orderId : null}
        courierSuggestions={
          order?.courier_id ? courierSuggestions.filter((id) => id !== order.courier_id) : courierSuggestions
        }
        onCancel={() => setReassignOpen(false)}
        onSuccess={() => {
          setReassignOpen(false);
          setReloadKey((k) => k + 1);
        }}
      />
      <CancelOrderModal
        open={cancelOpen}
        orderId={validOrderId ? orderId : null}
        onCancel={() => setCancelOpen(false)}
        onSuccess={() => {
          setCancelOpen(false);
          setReloadKey((k) => k + 1);
        }}
      />
    </div>
  );
}
