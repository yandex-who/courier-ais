import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import {
  Alert,
  Button,
  Card,
  Input,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import type { TableColumnsType, TablePaginationConfig } from "antd";
import { ReloadOutlined, SearchOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { fetchAdminOrders } from "../api/admin";
import type { AdminOrderListItem, OrderStatus } from "../api/types";
import { StatusTag } from "../components/StatusTag";
import { formatDateTimeShort, formatRub } from "../utils/format";
import { ORDER_STATUSES, STATUS_LABELS } from "../utils/labels";

const STATUS_OPTIONS = [
  { value: "", label: "Все статусы" },
  ...ORDER_STATUSES.map((status) => ({
    value: status,
    label: STATUS_LABELS[status],
  })),
];

const PAGE_SIZE_OPTIONS = ["10", "20", "50", "100"];

type PeriodFilter = "all" | "today" | "7d" | "30d";

const PERIOD_OPTIONS: { value: PeriodFilter; label: string }[] = [
  { value: "all", label: "За всё время" },
  { value: "today", label: "Сегодня" },
  { value: "7d", label: "За 7 дней" },
  { value: "30d", label: "За 30 дней" },
];

function periodThreshold(period: PeriodFilter): number | null {
  if (period === "today") return dayjs().startOf("day").valueOf();
  if (period === "7d") return dayjs().subtract(7, "day").valueOf();
  if (period === "30d") return dayjs().subtract(30, "day").valueOf();
  return null;
}

function parsePositiveInt(raw: string | null, fallback: number): number {
  const n = Number(raw);
  return Number.isInteger(n) && n > 0 ? n : fallback;
}

export function OrdersPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();

  const q = searchParams.get("q")?.trim() ?? "";
  const status = (searchParams.get("status") ?? "") as OrderStatus | "";
  const periodRaw = searchParams.get("period") ?? "all";
  const period: PeriodFilter = PERIOD_OPTIONS.some((o) => o.value === periodRaw)
    ? (periodRaw as PeriodFilter)
    : "all";
  const page = parsePositiveInt(searchParams.get("page"), 1);
  const rawPageSize = parsePositiveInt(searchParams.get("page_size"), 20);
  const pageSize = Math.min(100, Math.max(1, rawPageSize));

  const [searchText, setSearchText] = useState(q);
  const [items, setItems] = useState<AdminOrderListItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    setSearchText(q);
  }, [q]);

  // При возврате в окно панели (например, после создания заказа в мобильном
  // приложении) перезапрашиваем список, чтобы новый заказ появился сразу.
  useEffect(() => {
    const onFocus = () => setReloadKey((k) => k + 1);
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    setLoading(true);
    setError(null);

    fetchAdminOrders(
      {
        q: q || undefined,
        status: status || undefined,
        page,
        page_size: pageSize,
      },
      controller.signal,
    )
      .then((res) => {
        if (cancelled) return;
        setItems(res.items);
        setTotal(res.total);
      })
      .catch((e: unknown) => {
        if (controller.signal.aborted || cancelled) return;
        setError(e instanceof Error ? e.message : "Не удалось загрузить заказы");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [q, status, page, pageSize, reloadKey]);

  const updateParams = (
    patch: Record<string, string | null>,
    options?: { replace?: boolean },
  ) => {
    const next = new URLSearchParams(searchParams);
    for (const [key, value] of Object.entries(patch)) {
      if (value === null || value === "") next.delete(key);
      else next.set(key, value);
    }
    setSearchParams(next, { replace: options?.replace });
  };

  const applyQuery = (value: string) => {
    updateParams({ q: value.trim() || null, page: null });
  };

  const resetFilters = () => {
    setSearchParams(new URLSearchParams());
    setSearchText("");
  };

  const visibleItems = useMemo(() => {
    const threshold = periodThreshold(period);
    if (threshold === null) return items;
    return items.filter((item) => dayjs(item.created_at).valueOf() >= threshold);
  }, [items, period]);

  const hasFilters = Boolean(q) || Boolean(status) || period !== "all";

  const columns: TableColumnsType<AdminOrderListItem> = [
    {
      title: "№",
      dataIndex: "id",
      width: 88,
      render: (id: number) => (
        <Typography.Link
          onClick={() =>
            navigate(`/orders/${id}`, {
              state: { from: `${location.pathname}${location.search}` },
            })
          }
        >
          №{id}
        </Typography.Link>
      ),
    },
    {
      title: "Статус",
      dataIndex: "status",
      width: 140,
      render: (value: string) => <StatusTag status={value} />,
    },
    {
      title: "Получатель",
      dataIndex: "recipient_name",
      width: 170,
      ellipsis: true,
    },
    {
      title: "Телефон",
      dataIndex: "recipient_phone",
      width: 150,
      render: (phone: string) => phone || "—",
    },
    {
      title: "Адрес доставки",
      dataIndex: "dropoff_text",
      ellipsis: true,
      width: 260,
    },
    {
      title: "Курьер",
      dataIndex: "courier_id",
      width: 92,
      render: (id: number | null) => (id ? `#${id}` : "—"),
    },
    {
      title: "Стоимость",
      dataIndex: "price_rub",
      width: 130,
      render: (price: number) => formatRub(price),
    },
    {
      title: "Создан",
      dataIndex: "created_at",
      width: 150,
      render: (value: string) => formatDateTimeShort(value),
    },
    {
      title: "Тип",
      dataIndex: "is_test",
      width: 94,
      render: (isTest: boolean) =>
        isTest ? (
          <Tag className="mono-tag mono-tag--muted">Тестовый</Tag>
        ) : (
          <Tag className="mono-tag">Боевой</Tag>
        ),
    },
    {
      title: "Действия",
      key: "actions",
      width: 110,
      fixed: "right",
      render: (_, record) => (
        <Button
          size="small"
          type="primary"
          onClick={() =>
            navigate(`/orders/${record.id}`, {
              state: { from: `${location.pathname}${location.search}` },
            })
          }
        >
          Открыть
        </Button>
      ),
    },
  ];

  const handleTableChange = (pagination: TablePaginationConfig) => {
    const nextPage = pagination.current ?? 1;
    const nextSize = pagination.pageSize ?? pageSize;
    updateParams({
      page: nextPage > 1 ? String(nextPage) : null,
      page_size: nextSize !== 20 ? String(nextSize) : null,
    });
  };

  return (
    <div>
      <div className="page-title-row">
        <div>
          <Typography.Title level={3}>Заказы</Typography.Title>
          <Typography.Text type="secondary">
            Поиск по номеру заказа, телефону получателя, телефону клиента и
            адресам
          </Typography.Text>
        </div>
        <Button
          icon={<ReloadOutlined />}
          onClick={() => setReloadKey((k) => k + 1)}
        >
          Обновить
        </Button>
      </div>

      <Card style={{ marginBottom: 16 }}>
        <Space wrap align="center" size="middle" style={{ width: "100%" }}>
          <Input.Search
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            onSearch={applyQuery}
            placeholder="Номер, телефон или адрес"
            allowClear
            enterButton={<SearchOutlined />}
            style={{ width: 340, maxWidth: "100%" }}
            loading={loading}
          />
          <Select
            value={status}
            options={STATUS_OPTIONS}
            onChange={(value) =>
              updateParams({ status: value || null, page: null })
            }
            style={{ width: 190 }}
            aria-label="Фильтр по статусу"
          />
          <Select
            value={period}
            options={PERIOD_OPTIONS}
            onChange={(value) =>
              updateParams({
                period: value === "all" ? null : value,
                page: null,
              })
            }
            style={{ width: 180 }}
            aria-label="Фильтр по периоду"
          />
          {hasFilters && (
            <Button onClick={resetFilters}>Сбросить фильтры</Button>
          )}
        </Space>
        {period !== "all" && (
          <Typography.Paragraph
            type="secondary"
            style={{ fontSize: 12, marginTop: 10, marginBottom: 0 }}
          >
            Фильтр периода применяется к заказам на текущей странице: серверный
            поиск пока не принимает даты.
          </Typography.Paragraph>
        )}
      </Card>

      {error && (
        <Alert
          type="error"
          showIcon
          message="Не удалось загрузить заказы"
          description={error}
          action={
            <Button size="small" onClick={() => setReloadKey((k) => k + 1)}>
              Повторить
            </Button>
          }
          style={{ marginBottom: 16 }}
        />
      )}

      <Card>
        <Table<AdminOrderListItem>
          rowKey="id"
          columns={columns}
          dataSource={visibleItems}
          loading={loading}
          size="middle"
          scroll={{ x: 1450 }}
          onChange={handleTableChange}
          pagination={{
            current: page,
            pageSize,
            total,
            showSizeChanger: true,
            pageSizeOptions: PAGE_SIZE_OPTIONS,
            showTotal: (value) => `Всего заказов: ${value}`,
          }}
          locale={{
            emptyText: loading
              ? "Загрузка…"
              : hasFilters
                ? "Заказы по заданным фильтрам не найдены"
                : "Заказов пока нет",
          }}
        />
      </Card>
    </div>
  );
}
