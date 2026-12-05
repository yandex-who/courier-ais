import { API_URL, USE_MOCK } from "./config";
import { Order, Role } from "./types";

const MOCK_ORDERS: Order[] = [
  {
    id: 101, status: "В пути",
    pickup: { text: "ул. Ленина, 1", lat: 59.93, lon: 30.31, details: "подъезд 2" },
    delivery: { text: "пр. Мира, 15, кв. 4", lat: 59.95, lon: 30.35, details: "этаж 3" },
    recipient: { name: "Иван Петров", phone: "+79000000001" },
    parcel: { size: "M", weight: 2.5, fragile: true, description: "Посуда" },
    cost: 350, createdAt: "2026-12-05T09:00:00+03:00", expectedAt: "2026-12-05T12:30:00+03:00",
  },
  {
    id: 102, status: "Создан",
    pickup: { text: "ул. Гагарина, 7", lat: 59.9, lon: 30.3 },
    delivery: { text: "наб. Фонтанки, 20", lat: 59.94, lon: 30.34 },
    recipient: { name: "Анна Смирнова", phone: "+79000000002" },
    parcel: { size: "S", weight: 0.5 },
    cost: 220, createdAt: "2026-12-05T10:15:00+03:00",
  },
  {
    id: 99, status: "Доставлен",
    pickup: { text: "ул. Садовая, 3", lat: 59.92, lon: 30.32 },
    delivery: { text: "ул. Рубинштейна, 8", lat: 59.93, lon: 30.34 },
    recipient: { name: "Олег Иванов", phone: "+79000000003" },
    parcel: { size: "L", weight: 12 },
    cost: 640, createdAt: "2026-12-03T14:00:00+03:00", deliveredAt: "2026-12-03T16:10:00+03:00",
  },
  {
    id: 95, status: "Отменён",
    pickup: { text: "ул. Бассейная, 5", lat: 59.85, lon: 30.28 },
    delivery: { text: "пр. Просвещения, 40", lat: 60.04, lon: 30.33 },
    recipient: { name: "Мария Орлова", phone: "+79000000004" },
    parcel: { size: "S", weight: 1 },
    cost: 300, createdAt: "2026-12-01T11:00:00+03:00", cancelReason: "Передумал клиент",
  },
];

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function request<T>(path: string, token?: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  });
  if (!res.ok) throw new Error(`Ошибка ${res.status}`);
  return res.json();
}

// ПРЕДПОЛОЖЕНИЕ: POST /v1/auth/login { phone, password } -> { access_token, role }
export async function login(phone: string, password: string): Promise<{ token: string; role: Role }> {
  if (USE_MOCK) {
    await sleep(500);
    // в моках: этот номер входит как курьер, остальные как клиенты
    const role: Role = phone === "+79990000000" ? "courier" : "client";
    return { token: "mock-token", role };
  }
  const data = await request<{ access_token: string; role: Role }>("/v1/auth/login", undefined, {
    method: "POST",
    body: JSON.stringify({ phone, password }),
  });
  return { token: data.access_token, role: data.role };
}

// ПРЕДПОЛОЖЕНИЕ: GET /v1/orders -> Order[] (сервер сам фильтрует по роли)
export async function getOrders(token: string): Promise<Order[]> {
  if (USE_MOCK) {
    await sleep(500);
    return MOCK_ORDERS;
  }
  return request<Order[]>("/v1/orders", token);
}

// ПРЕДПОЛОЖЕНИЕ: GET /v1/orders/{id} -> Order
export async function getOrder(token: string, id: number): Promise<Order> {
  if (USE_MOCK) {
    await sleep(300);
    const o = MOCK_ORDERS.find((x) => x.id === id);
    if (!o) throw new Error("Заказ не найден");
    return o;
  }
  return request<Order>(`/v1/orders/${id}`, token);
}