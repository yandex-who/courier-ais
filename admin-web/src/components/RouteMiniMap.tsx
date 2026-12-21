import { useMemo } from "react";
import type { OrderRouteResponse } from "../api/types";
import { routeGeometryPoints } from "../utils/route";

export type MapPointKind = "pickup" | "dropoff" | "courier";
export type MapPoint = {
  kind: MapPointKind;
  lat: number;
  lon: number;
  caption?: string;
};

type RouteMiniMapProps = {
  pickup?: { lat?: number; lon?: number; text?: string } | null;
  dropoff?: { lat?: number; lon?: number; text?: string } | null;
  courier?: { lat: number; lon: number; recorded_at?: string } | null;
  /** Маршрут из dispatch: если есть геометрия — рисуется реальная линия дорог. */
  route?: OrderRouteResponse | null;
  height?: number;
  onPointClick?: (point: MapPoint) => void;
};

const VIEW_W = 640;
const VIEW_H = 360;
const PAD = 46;

const COLORS: Record<MapPointKind, string> = {
  pickup: "#000000",
  dropoff: "#555555",
  courier: "#777777",
};

const GLYPHS: Record<MapPointKind, string> = {
  pickup: "А",
  dropoff: "Б",
  courier: "К",
};

const DEFAULT_CAPTIONS: Record<MapPointKind, string> = {
  pickup: "Забор",
  dropoff: "Доставка",
  courier: "Курьер",
};

/**
 * Упрощённая SVG-схема маршрута: забор, доставка и (если есть) курьер.
 * Не тянет картографическую библиотеку и работает без API-ключа.
 */
export function RouteMiniMap({
  pickup,
  dropoff,
  courier,
  route,
  height = 240,
  onPointClick,
}: RouteMiniMapProps) {
  const geometry = useMemo(() => routeGeometryPoints(route), [route]);

  const points = useMemo<MapPoint[]>(() => {
    const list: MapPoint[] = [];
    if (
      pickup &&
      typeof pickup.lat === "number" &&
      typeof pickup.lon === "number" &&
      Number.isFinite(pickup.lat) &&
      Number.isFinite(pickup.lon)
    ) {
      list.push({
        kind: "pickup",
        lat: pickup.lat,
        lon: pickup.lon,
        caption: pickup.text || DEFAULT_CAPTIONS.pickup,
      });
    }
    if (
      dropoff &&
      typeof dropoff.lat === "number" &&
      typeof dropoff.lon === "number" &&
      Number.isFinite(dropoff.lat) &&
      Number.isFinite(dropoff.lon)
    ) {
      list.push({
        kind: "dropoff",
        lat: dropoff.lat,
        lon: dropoff.lon,
        caption: dropoff.text || DEFAULT_CAPTIONS.dropoff,
      });
    }
    if (
      courier &&
      Number.isFinite(courier.lat) &&
      Number.isFinite(courier.lon)
    ) {
      list.push({
        kind: "courier",
        lat: courier.lat,
        lon: courier.lon,
        caption: "Курьер",
      });
    }
    return list;
  }, [pickup, dropoff, courier]);

  const layout = useMemo(() => {
    const allPoints = [
      ...geometry.map((p) => ({ lat: p.lat, lon: p.lon })),
      ...points.map((p) => ({ lat: p.lat, lon: p.lon })),
    ];
    if (!allPoints.length) {
      return {
        projected: [] as Array<{ point: MapPoint; px: number; py: number }>,
        geometryPath: "",
      };
    }
    const meanLatRad =
      (allPoints.reduce((sum, p) => sum + p.lat, 0) / allPoints.length) *
      (Math.PI / 180);
    const cosLat = Math.max(Math.cos(meanLatRad), 0.2);
    const raw = allPoints.map((p) => ({
      x: p.lon * cosLat,
      y: -p.lat,
    }));
    const xs = raw.map((r) => r.x);
    const ys = raw.map((r) => r.y);
    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    const minY = Math.min(...ys);
    const maxY = Math.max(...ys);
    const spanX = Math.max(maxX - minX, 0.0005);
    const spanY = Math.max(maxY - minY, 0.0005);
    const innerW = VIEW_W - PAD * 2;
    const innerH = VIEW_H - PAD * 2;
    const scale = Math.min(innerW / spanX, innerH / spanY);
    const midX = (minX + maxX) / 2;
    const midY = (minY + maxY) / 2;
    const project = (r: { x: number; y: number }) => ({
      px: VIEW_W / 2 + (r.x - midX) * scale,
      py: VIEW_H / 2 + (r.y - midY) * scale,
    });

    const geometryPath = raw
      .slice(0, geometry.length)
      .map((r, index) => {
        const { px, py } = project(r);
        return `${index === 0 ? "M" : "L"}${px.toFixed(1)} ${py.toFixed(1)}`;
      })
      .join(" ");

    const pointRaws = raw.slice(geometry.length);
    const projected = points.map((point, index) => ({
      point,
      ...project(pointRaws[index]),
    }));

    return { projected, geometryPath };
  }, [geometry, points]);

  const { projected, geometryPath } = layout;
  const hasGeometry = geometry.length >= 2;
  const pickupPos = projected.find((p) => p.point.kind === "pickup");
  const dropoffPos = projected.find((p) => p.point.kind === "dropoff");
  const courierPos = projected.find((p) => p.point.kind === "courier");

  return (
    <div
      className="route-mini-map"
      style={{ height, borderRadius: 8, overflow: "hidden" }}
    >
      <svg
        viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
        width="100%"
        height="100%"
        role="img"
        aria-label="Схема маршрута заказа"
      >
        <defs>
          <linearGradient id="map-bg" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#ffffff" />
            <stop offset="100%" stopColor="#f2f2f2" />
          </linearGradient>
        </defs>
        <rect width={VIEW_W} height={VIEW_H} fill="url(#map-bg)" />
        {Array.from({ length: 9 }).map((_, i) => (
          <line
            key={`v-${i}`}
            x1={(VIEW_W / 8) * i}
            y1={0}
            x2={(VIEW_W / 8) * i}
            y2={VIEW_H}
            stroke="#dddddd"
            strokeWidth={1}
          />
        ))}
        {Array.from({ length: 6 }).map((_, i) => (
          <line
            key={`h-${i}`}
            x1={0}
            y1={(VIEW_H / 5) * i}
            x2={VIEW_W}
            y2={(VIEW_H / 5) * i}
            stroke="#dddddd"
            strokeWidth={1}
          />
        ))}

        {hasGeometry ? (
          <path
            d={geometryPath}
            fill="none"
            stroke="#000000"
            strokeWidth={3}
            strokeLinecap="round"
            strokeLinejoin="round"
            opacity={0.75}
          />
        ) : (
          <>
            {pickupPos && dropoffPos && (
              <line
                x1={pickupPos.px}
                y1={pickupPos.py}
                x2={dropoffPos.px}
                y2={dropoffPos.py}
                stroke="#000000"
                strokeWidth={3}
                strokeDasharray="8 6"
                strokeLinecap="round"
                opacity={0.65}
              />
            )}
            {courierPos && dropoffPos && (
              <line
                x1={courierPos.px}
                y1={courierPos.py}
                x2={dropoffPos.px}
                y2={dropoffPos.py}
                stroke="#555555"
                strokeWidth={2}
                strokeDasharray="3 5"
                strokeLinecap="round"
                opacity={0.8}
              />
            )}
          </>
        )}

        {projected.length === 0 && (
          <text
            x={VIEW_W / 2}
            y={VIEW_H / 2}
            textAnchor="middle"
            fill="#777777"
            fontSize={18}
          >
            Нет координат для отображения
          </text>
        )}

        {projected.map(({ point, px, py }) => {
          const clickable = Boolean(onPointClick);
          const label = point.caption ?? DEFAULT_CAPTIONS[point.kind];
          const shortLabel =
            label.length > 26 ? `${label.slice(0, 24)}…` : label;
          return (
            <g
              key={point.kind}
              transform={`translate(${px} ${py})`}
              onClick={clickable ? () => onPointClick?.(point) : undefined}
              style={{ cursor: clickable ? "pointer" : "default" }}
            >
              <title>{label}</title>
              {point.kind === "courier" && (
                <circle
                  r={24}
                  fill={COLORS.courier}
                  opacity={0.16}
                />
              )}
              <circle r={17} fill={COLORS[point.kind]} />
              <text
                y={6}
                textAnchor="middle"
                fill="#fff"
                fontSize={16}
                fontWeight={700}
              >
                {GLYPHS[point.kind]}
              </text>
              <text
                y={34}
                textAnchor="middle"
                fill="#000000"
                fontSize={12}
                paintOrder="stroke"
                stroke="#ffffff"
                strokeWidth={3}
              >
                {shortLabel}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
