import type { Schemas } from "./api";

/**
 * Геометрия маршрута dispatch (GeoJSON [lon, lat]) → координаты для Яндекс.Карт
 * [lat, lon]. Некорректные пары отбрасываются; если валидных точек меньше двух,
 * линии маршрута нет — карта оставляет схематичную прямую A–B.
 */
export function routeLineCoordinates(
  route: Schemas["OrderRouteResponse"] | null | undefined,
): [number, number][] {
  const coords: unknown = route?.geometry?.coordinates;
  if (!Array.isArray(coords) || coords.length < 2) return [];

  const points: [number, number][] = [];
  for (const pair of coords) {
    if (!Array.isArray(pair) || pair.length < 2) continue;
    const lon = pair[0];
    const lat = pair[1];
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
      points.push([lat, lon]);
    }
  }
  return points.length >= 2 ? points : [];
}

/** Короткая подпись маршрута под картой (как в admin-web). */
export function routeSummary(route: Schemas["OrderRouteResponse"]): string {
  const distance = route.distance_km.toFixed(1).replace(".", ",");
  const parts = [`Маршрут: ${distance} км`, `~${route.duration_min} мин`];
  if (route.degraded) parts.push("упрощённый (OSRM недоступен)");
  return parts.join(" · ");
}
