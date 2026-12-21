import type { OrderRouteResponse } from "../api/types";

export type RouteGeometryPoint = { lat: number; lon: number };

/**
 * Геометрия маршрута dispatch (GeoJSON [lon, lat]) → точки {lat, lon}.
 * Некорректные пары отбрасываются; если валидных точек меньше двух,
 * маршрута для отрисовки нет — карта использует схематичную прямую.
 */
export function routeGeometryPoints(
  route: OrderRouteResponse | null | undefined,
): RouteGeometryPoint[] {
  const coords = route?.geometry?.coordinates;
  if (!Array.isArray(coords) || coords.length < 2) return [];

  const points: RouteGeometryPoint[] = [];
  for (const pair of coords) {
    if (!Array.isArray(pair) || pair.length < 2) continue;
    const [lon, lat] = pair;
    if (
      typeof lat === "number" &&
      typeof lon === "number" &&
      Number.isFinite(lat) &&
      Number.isFinite(lon) &&
      lat >= -90 &&
      lat <= 90 &&
      lon >= -180 &&
      lon <= 180
    ) {
      points.push({ lat, lon });
    }
  }
  return points.length >= 2 ? points : [];
}

/** Короткая подпись маршрута для карточки заказа и карты. */
export function routeSummary(route: OrderRouteResponse): string {
  const distance = route.distance_km.toFixed(1).replace(".", ",");
  const parts = [`Маршрут: ${distance} км`, `~${route.duration_min} мин`];
  if (route.degraded) parts.push("упрощённый (OSRM недоступен)");
  return parts.join(" · ");
}
