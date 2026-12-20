import React, { useEffect, useMemo, useRef } from "react";
import { StyleSheet, Text, View } from "react-native";
import { WebView } from "react-native-webview";
import { colors } from "../theme";

/**
 * Карта заказа на Яндекс JS API внутри WebView (задача 9).
 * Маркеры A (забрать) и B (доставить) ставятся при загрузке, маркер курьера
 * обновляется без пересоздания WebView: снаружи вызывается window.setCourier().
 */

type Point = { lat: number; lon: number };

type Props = {
  pickup: Point;
  dropoff: Point;
  courier?: Point | null;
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
    var pending = null;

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
      map.setBounds(map.geoObjects.getBounds(), { checkZoomRange: true, zoomMargin: 40 });
      if (pending) { window.setCourier(pending[0], pending[1]); pending = null; }
    });
  </script>
</body>
</html>`;
}

export default function OrderMap({ pickup, dropoff, courier, height = 220 }: Props) {
  const web = useRef<React.ComponentRef<typeof WebView>>(null);
  const lastCourier = useRef<Point | null>(null);

  // Маркеры A/B зависят только от адресов: при смене позиции курьера карту не пересоздаём
  const html = useMemo(
    () => buildHtml(pickup, dropoff),
    [pickup.lat, pickup.lon, dropoff.lat, dropoff.lon],
  );

  const injectCourier = (p: Point) => {
    web.current?.injectJavaScript(
      `window.setCourier && window.setCourier(${p.lat}, ${p.lon}); true;`,
    );
  };

  useEffect(() => {
    lastCourier.current = courier ?? null;
    if (courier) injectCourier(courier);
  }, [courier?.lat, courier?.lon]);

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
        // позиция могла прийти до загрузки страницы — досылаем после загрузки
        onLoadEnd={() => {
          if (lastCourier.current) injectCourier(lastCourier.current);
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
