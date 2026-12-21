import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, Space, Spin } from "antd";
import type { Address, OrderRouteResponse } from "../api/types";
import type { CourierPosition } from "../hooks/useOrderPosition";
import { routeGeometryPoints } from "../utils/route";
import { RouteMiniMap } from "./RouteMiniMap";

let yandexLoaderPromise: Promise<any> | null = null;

function loadYandexMaps(apiKey: string): Promise<any> {
  if (window.ymaps) {
    return new Promise((resolve) => {
      window.ymaps.ready(() => resolve(window.ymaps));
    });
  }
  if (yandexLoaderPromise) return yandexLoaderPromise;

  yandexLoaderPromise = new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = `https://api-maps.yandex.ru/2.1/?lang=ru_RU&apikey=${encodeURIComponent(
      apiKey,
    )}`;
    script.async = true;
    script.onload = () => {
      if (!window.ymaps) {
        yandexLoaderPromise = null;
        reject(new Error("Яндекс.Карты загрузились без глобального объекта ymaps"));
        return;
      }
      window.ymaps.ready(() => resolve(window.ymaps));
    };
    script.onerror = () => {
      yandexLoaderPromise = null;
      script.remove();
      reject(new Error("Не удалось загрузить JavaScript API Яндекс.Карт"));
    };
    document.head.appendChild(script);
  });
  return yandexLoaderPromise;
}

type YandexOrderMapProps = {
  orderId: number;
  pickup?: Address | null;
  dropoff?: Address | null;
  courier?: CourierPosition | null;
  /** Маршрут из dispatch: реальная геометрия вместо прямой пунктирной линии. */
  route?: OrderRouteResponse | null;
  height?: number;
  onOpenOrder: (orderId: number) => void;
};

/**
 * Карта Яндекс.Карт (JS API 2.1) для выбранного заказа: маршрут из dispatch
 * (геометрия OSRM), забор, доставка и живая позиция курьера. Если ключ не
 * задан или API недоступен — мягко откатывается на SVG-схему маршрута.
 */
export function YandexOrderMap({
  orderId,
  pickup,
  dropoff,
  courier,
  route,
  height = 480,
  onOpenOrder,
}: YandexOrderMapProps) {
  const apiKey = (import.meta.env.VITE_YANDEX_MAPS_API_KEY ?? "").trim();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<any>(null);
  const onOpenRef = useRef(onOpenOrder);
  onOpenRef.current = onOpenOrder;
  const geometry = useMemo(() => routeGeometryPoints(route), [route]);

  const [mapReady, setMapReady] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!apiKey) return;
    let cancelled = false;
    setError(null);

    loadYandexMaps(apiKey)
      .then((ymaps) => {
        if (cancelled || !containerRef.current) return;
        const map = new ymaps.Map(containerRef.current, {
          center: [59.9343, 30.3351],
          zoom: 11,
          controls: ["zoomControl", "fullscreenControl", "geolocationControl"],
        });
        mapRef.current = map;
        setMapReady(true);
      })
      .catch((e: unknown) => {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : "Ошибка Яндекс.Карт");
      });

    return () => {
      cancelled = true;
      if (mapRef.current) {
        try {
          mapRef.current.destroy();
        } catch {
          // ignore
        }
        mapRef.current = null;
      }
    };
  }, [apiKey]);

  useEffect(() => {
    if (!mapReady || !mapRef.current || !window.ymaps) return;
    const ymaps = window.ymaps;
    const map = mapRef.current;
    map.geoObjects.removeAll();

    const points: Array<[number, number]> = [];
    const hasPickup = Boolean(pickup && Number.isFinite(pickup.lat) && Number.isFinite(pickup.lon));
    const hasDropoff = Boolean(
      dropoff && Number.isFinite(dropoff.lat) && Number.isFinite(dropoff.lon),
    );
    const hasCourier = Boolean(
      courier && Number.isFinite(courier.lat) && Number.isFinite(courier.lon),
    );

    if (hasPickup && pickup) {
      points.push([pickup.lat, pickup.lon]);
    }
    if (hasDropoff && dropoff) {
      points.push([dropoff.lat, dropoff.lon]);
    }
    if (hasCourier && courier) {
      points.push([courier.lat, courier.lon]);
    }

    const open = () => onOpenRef.current(orderId);

    if (geometry.length >= 2) {
      // Реальная геометрия маршрута из dispatch (координаты уже [lat, lon]).
      const line = new ymaps.Polyline(
        geometry.map((p) => [p.lat, p.lon]),
        {},
        {
          strokeColor: "#000000",
          strokeWidth: 4,
          strokeOpacity: 0.8,
        },
      );
      map.geoObjects.add(line);
    } else if (hasPickup && hasDropoff && pickup && dropoff) {
      const line = new ymaps.Polyline(
        [
          [pickup.lat, pickup.lon],
          [dropoff.lat, dropoff.lon],
        ],
        {},
        {
          strokeColor: "#000000",
          strokeWidth: 3,
          strokeOpacity: 0.65,
          strokeStyle: "dash",
        },
      );
      map.geoObjects.add(line);
    }

    const addPlacemark = (
      coords: [number, number],
      preset: string,
      caption: string,
      hint: string,
    ) => {
      const placemark = new ymaps.Placemark(
        coords,
        {
          hintContent: hint,
          balloonContentHeader: caption,
          balloonContent: hint,
        },
        { preset, hasBalloon: true },
      );
      placemark.events.add("click", open);
      map.geoObjects.add(placemark);
    };

    if (hasPickup && pickup) {
      addPlacemark(
        [pickup.lat, pickup.lon],
        "islands#blackIcon",
        "Забор",
        `Забор: ${pickup.text}`,
      );
    }
    if (hasDropoff && dropoff) {
      addPlacemark(
        [dropoff.lat, dropoff.lon],
        "islands#grayIcon",
        "Доставка",
        `Доставка: ${dropoff.text}`,
      );
    }
    if (hasCourier && courier) {
      addPlacemark(
        [courier.lat, courier.lon],
        "islands#blackIcon",
        "Курьер",
        `Курьер заказа №${orderId} — нажмите, чтобы открыть карточку`,
      );
    }

    if (points.length > 1 || geometry.length >= 2) {
      const bounds = map.geoObjects.getBounds();
      if (bounds) {
        map.setBounds(bounds, { checkZoomRange: true, zoomMargin: 40 });
      }
    } else if (points.length === 1) {
      map.setCenter(points[0], 14);
    }
  }, [mapReady, orderId, pickup, dropoff, courier, geometry]);

  if (!apiKey) {
    return (
      <Space direction="vertical" size="small" style={{ width: "100%" }}>
        <Alert
          type="info"
          showIcon
          message="Яндекс.Карты не подключены"
          description="Не задан VITE_YANDEX_MAPS_API_KEY — показана упрощённая SVG-схема маршрута. Нажмите на точку, чтобы открыть карточку заказа."
        />
        <RouteMiniMap
          pickup={pickup}
          dropoff={dropoff}
          courier={courier}
          route={route}
          height={height}
          onPointClick={() => onOpenOrder(orderId)}
        />
      </Space>
    );
  }

  if (error) {
    return (
      <Space direction="vertical" size="small" style={{ width: "100%" }}>
        <Alert
          type="warning"
          showIcon
          message="Не удалось загрузить Яндекс.Карты"
          description={`${error}. Показана упрощённая SVG-схема.`}
        />
        <RouteMiniMap
          pickup={pickup}
          dropoff={dropoff}
          courier={courier}
          route={route}
          height={height}
          onPointClick={() => onOpenOrder(orderId)}
        />
      </Space>
    );
  }

  return (
    <div className="yandex-map-wrap">
      <div
        ref={containerRef}
        className="map-canvas"
        style={{ height }}
        aria-label={`Карта заказа №${orderId}`}
      />
      {!mapReady && (
        <div className="map-loading">
          <Spin tip="Загрузка карты…" />
        </div>
      )}
    </div>
  );
}
