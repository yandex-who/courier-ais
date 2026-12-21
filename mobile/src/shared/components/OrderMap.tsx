import React, { useCallback, useEffect, useMemo, useRef } from "react";
import { StyleSheet, Text, View } from "react-native";
import { WebView } from "react-native-webview";
import type { Schemas } from "../api";
import { routeLineCoordinates } from "../route";
import { colors } from "../theme";

/**
 * Карта заказа на Яндекс JS API внутри WebView (задача 9).
 * Маркеры A (забрать) и B (доставить) ставятся при загрузке, маркер курьера
 * и линия маршрута (геометрия OSRM из dispatch) обновляются без пересоздания
 * WebView: снаружи вызываются window.setCourier() и window.setRoute().
 */

type Point = { lat: number; lon: number };

type Props = {
  pickup: Point;
  dropoff: Point;
  courier?: Point | null;
  /** Маршрут из GET /v1/orders/{id}/route (для клиента и курьера). */
  route?: Schemas["OrderRouteResponse"] | null;
  height?: number;
};

const MAPS_KEY = process.env.EXPO_PUBLIC_YANDEX_MAPS_KEY;

function buildHtml(pickup: Point, dropoff: Point): string {
  const centerLat = (pickup.lat + dropoff.lat) / 2;
  const centerLon = (pickup.lon + dropoff.lon) / 2;
  // Внутри HTML не используем шаблонные строки JS, чтобы не конфликтовать с внешним шаблоном.
  return `<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1" />
  <style>html, body, #map { margin: 0; padding: 0; height: 100%; }</style>
  <script src="https://api-maps.yandex.ru/2.1/?apikey=${MAPS_KEY}&lang=ru_RU"></script>
</head>
<body>
  <div id="map"></div>
  <script>
    var map = null;
    var courier = null;
    var directLine = null;
    var routeLine = null;
    var pending = null;
    var pendingRoute = null;
    var pendingDegraded = false;

    function addDirectLine() {
      directLine = new ymaps.Polyline(
        [[${pickup.lat}, ${pickup.lon}], [${dropoff.lat}, ${dropoff.lon}]],
        {},
        { strokeColor: "#000000", strokeWidth: 3, strokeOpacity: 0.55, strokeStyle: "dash" }
      );
      map.geoObjects.add(directLine);
    }

    function fitBounds() {
      var bounds = map.geoObjects.getBounds();
      if (bounds) map.setBounds(bounds, { checkZoomRange: true, zoomMargin: 40 });
    }

    function applyRoute(coords, degraded) {
      if (!map) { pendingRoute = coords; pendingDegraded = !!degraded; return; }
      if (routeLine) {
        map.geoObjects.remove(routeLine);
        routeLine = null;
      }
      if (coords && coords.length >= 2) {
        if (directLine) {
          map.geoObjects.remove(directLine);
          directLine = null;
        }
        routeLine = new ymaps.Polyline(coords, {}, {
          strokeColor: "#000000",
          strokeWidth: 4,
          strokeOpacity: degraded ? 0.65 : 0.85,
          strokeStyle: degraded ? "dash" : "solid"
        });
        map.geoObjects.add(routeLine);
      } else if (!directLine) {
        addDirectLine();
      }
      fitBounds();
    }

    window.setRoute = function (coords, degraded) {
      applyRoute(coords, degraded);
    };

    window.setCourier = function (lat, lon) {
      if (!map) { pending = [lat, lon]; return; }
      if (!courier) {
        courier = new ymaps.Placemark([lat, lon], { hintContent: "Курьер", iconContent: "К" },
          { preset: "islands#blackStretchyIcon" });
        map.geoObjects.add(courier);
      } else {
        courier.geometry.setCoordinates([lat, lon]);
      }
    };

    ymaps.ready(function () {
      map = new ymaps.Map("map", {
        center: [${centerLat}, ${centerLon}],
        zoom: 13,
        controls: []
      });
      var pickup = new ymaps.Placemark([${pickup.lat}, ${pickup.lon}], { hintContent: "Забрать", iconContent: "A" },
        { preset: "islands#blackStretchyIcon" });
      var dropoff = new ymaps.Placemark([${dropoff.lat}, ${dropoff.lon}], { hintContent: "Доставить", iconContent: "B" },
        { preset: "islands#blackStretchyIcon" });
      map.geoObjects.add(pickup).add(dropoff);
      addDirectLine();
      if (pending) { window.setCourier(pending[0], pending[1]); pending = null; }
      if (pendingRoute) {
        applyRoute(pendingRoute, pendingDegraded);
        pendingRoute = null;
      } else {
        fitBounds();
      }
    });
  </script>
</body>
</html>`;
}

export default function OrderMap({ pickup, dropoff, courier, route, height = 220 }: Props) {
  const web = useRef<React.ComponentRef<typeof WebView>>(null);
  const lastCourier = useRef<Point | null>(null);
  const lastRoute = useRef<{ coords: [number, number][]; degraded: boolean }>({
    coords: [],
    degraded: false,
  });

  // Маркеры A/B зависят только от адресов: при смене позиции курьера или
  // появлении маршрута карту не пересоздаём — обновляем её через injectJavaScript.
  const html = useMemo(
    () => buildHtml(pickup, dropoff),
    [pickup.lat, pickup.lon, dropoff.lat, dropoff.lon],
  );

  const injectCourier = useCallback((p: Point) => {
    web.current?.injectJavaScript(
      `window.setCourier && window.setCourier(${p.lat}, ${p.lon}); true;`,
    );
  }, []);

  const injectRoute = useCallback((coords: [number, number][], degraded: boolean) => {
    web.current?.injectJavaScript(
      `window.setRoute && window.setRoute(${JSON.stringify(coords)}, ${degraded ? "true" : "false"}); true;`,
    );
  }, []);

  useEffect(() => {
    lastCourier.current = courier ?? null;
    if (courier) injectCourier(courier);
  }, [courier?.lat, courier?.lon, injectCourier]);

  const routeCoords = useMemo(() => routeLineCoordinates(route), [route]);
  const routeKey = useMemo(() => JSON.stringify(routeCoords), [routeCoords]);
  const routeDegraded = !!route?.degraded;
  useEffect(() => {
    lastRoute.current = { coords: routeCoords, degraded: routeDegraded };
    injectRoute(routeCoords, routeDegraded);
  }, [routeKey, routeDegraded, injectRoute]);

  if (!MAPS_KEY) {
    return (
      <View style={[s.fallback, { height }]}>
        <Text style={s.fallbackText}>Карта недоступна: не задан EXPO_PUBLIC_YANDEX_MAPS_KEY</Text>
      </View>
    );
  }

  return (
    <View style={[s.wrap, { height }]}>
      <WebView
        ref={web}
        source={{ html }}
        originWhitelist={["*"]}
        javaScriptEnabled
        domStorageEnabled
        style={s.web}
        // позиция и маршрут могли прийти до загрузки страницы — досылаем после загрузки
        onLoadEnd={() => {
          if (lastCourier.current) injectCourier(lastCourier.current);
          injectRoute(lastRoute.current.coords, lastRoute.current.degraded);
        }}
      />
    </View>
  );
}

const s = StyleSheet.create({
  wrap: { borderWidth: 1, borderColor: colors.line, borderRadius: 12, overflow: "hidden" },
  web: { flex: 1, backgroundColor: colors.bg },
  fallback: { alignItems: "center", justifyContent: "center", borderWidth: 1, borderColor: colors.line, borderRadius: 12, padding: 16 },
  fallbackText: { color: colors.textMuted, textAlign: "center" },
});
