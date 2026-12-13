"""Лёгкая визуализация маршрута курьера в браузере.

Генерирует самодостаточный HTML с Leaflet (CDN) и открывает его. Никаких
дополнительных Python-зависимостей: только стандартная библиотека.
"""
from __future__ import annotations

import json
import tempfile
import webbrowser
from collections.abc import Sequence
from pathlib import Path
from typing import Any


_TEMPLATE = """<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>__TITLE__</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
  <style>
    html, body, #map { height: 100%; margin: 0; }
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
    .panel {
      position: absolute; z-index: 1000; top: 14px; left: 14px;
      background: rgba(255,255,255,.95); border-radius: 10px;
      padding: 12px 14px; box-shadow: 0 2px 12px rgba(0,0,0,.18);
      max-width: 340px; font-size: 14px; line-height: 1.45;
    }
    .panel .title { font-weight: 700; font-size: 16px; margin-bottom: 6px; }
    .panel .row { color: #333; }
    .badge {
      display: inline-block; margin-top: 8px; padding: 2px 8px;
      border-radius: 999px; font-size: 12px; font-weight: 600;
    }
    .badge.ok { background: #dcfce7; color: #166534; }
    .badge.degraded { background: #ffedd5; color: #9a3412; }
    .legend { margin-top: 8px; font-size: 12px; color: #555; }
    .dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 4px; }
    .stop-marker {
      width: 28px; height: 28px; border-radius: 50%; color: #fff;
      font: 700 13px/28px sans-serif; text-align: center;
      border: 2px solid #fff; box-shadow: 0 1px 5px rgba(0,0,0,.45);
    }
    .start-marker {
      width: 28px; height: 28px; border-radius: 50%; color: #fff;
      font: 700 13px/28px sans-serif; text-align: center;
      background: #111; border: 2px solid #fff; box-shadow: 0 1px 5px rgba(0,0,0,.45);
    }
  </style>
</head>
<body>
  <div id="map"></div>
  <div class="panel">
    <div class="title">__TITLE__</div>
    <div class="row">__SUMMARY__</div>
    <div class="row">__ASSIGNMENT__</div>
    __BADGE__
    <div class="legend">
      <span class="dot" style="background:#16a34a"></span>забор
      <span class="dot" style="background:#dc2626; margin-left:10px"></span>доставка
      <span class="dot" style="background:#2563eb; margin-left:10px"></span>маршрут
    </div>
  </div>
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <script>
    const route = __ROUTE_JSON__;
    const start = __START_JSON__;
    const stops = __STOPS_JSON__;

    const map = L.map("map");
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(map);

    function esc(value) {
      return String(value).replace(/[&<>"']/g, (c) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
      }[c]));
    }

    let geometry = route.geometry;
    if (!geometry || !geometry.coordinates || geometry.coordinates.length < 2) {
      geometry = {
        type: "LineString",
        coordinates: [[start.lon, start.lat], ...stops.map((s) => [s.lon, s.lat])],
      };
    }

    const line = L.geoJSON(geometry, {
      style: {
        color: route.degraded ? "#ea580c" : "#2563eb",
        weight: route.degraded ? 5 : 6,
        opacity: 0.85,
        dashArray: route.degraded ? "8 8" : null,
      },
    }).addTo(map);

    L.marker([start.lat, start.lon], {
      icon: L.divIcon({
        className: "",
        html: '<div class="start-marker">К</div>',
        iconSize: [28, 28],
        iconAnchor: [14, 14],
      }),
    }).addTo(map).bindPopup("Старт курьера #" + route.courier_id);

    stops.forEach((s) => {
      const isPickup = s.stop_type === "pickup";
      const color = isPickup ? "#16a34a" : "#dc2626";
      const title = isPickup ? "Забор" : "Доставка";
      L.marker([s.lat, s.lon], {
        icon: L.divIcon({
          className: "",
          html: `<div class="stop-marker" style="background:${color}">${s.seq}</div>`,
          iconSize: [28, 28],
          iconAnchor: [14, 14],
        }),
      }).addTo(map).bindPopup(
        `<b>${s.seq}. ${title}</b><br>${esc(s.address_text)}<br>заказ #${s.order_id}`,
      );
    });

    const bounds = line.getBounds();
    if (bounds.isValid()) {
      map.fitBounds(bounds, { padding: [40, 40] });
    } else {
      map.setView([start.lat, start.lon], 14);
    }
  </script>
</body>
</html>
"""


def _json_for_script(value: Any) -> str:
    # Экранируем </script>, чтобы адрес с таким текстом не сломал страницу.
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")


def render_route_map(
    *,
    courier_id: int,
    distance_km: float,
    duration_min: int,
    degraded: bool,
    stops: Sequence[Any],
    geometry: dict[str, Any] | None,
    start: tuple[float, float],
    assigned_courier_id: int | None = None,
    output_path: str | Path | None = None,
    open_browser: bool = True,
) -> Path:
    """Собирает HTML-карту маршрута и возвращает путь к файлу.

    ``stops`` — объекты с полями order_id/stop_type/address_text/lat/lon/seq.
    ``geometry`` — GeoJSON LineString (координаты [lon, lat]) или None.
    """
    stop_rows = [
        {
            "order_id": stop.order_id,
            "stop_type": stop.stop_type,
            "address_text": stop.address_text,
            "lat": stop.lat,
            "lon": stop.lon,
            "seq": stop.seq,
        }
        for stop in stops
    ]

    route = {
        "courier_id": courier_id,
        "distance_km": distance_km,
        "duration_min": duration_min,
        "degraded": degraded,
        "geometry": geometry,
    }

    title = f"Маршрут курьера #{courier_id}"
    summary = (
        f"{distance_km:.2f} км · {duration_min} мин · "
        f"{len(stop_rows)} остановок"
    )
    assignment = (
        f"Автоназначение: курьер #{assigned_courier_id}"
        if assigned_courier_id is not None
        else "Автоназначение: не сработало"
    )
    badge = (
        '<span class="badge degraded">degraded: без OSRM, линия по прямой</span>'
        if degraded
        else '<span class="badge ok">OSRM: дорожный маршрут</span>'
    )

    html = _TEMPLATE
    replacements = {
        "__TITLE__": title,
        "__SUMMARY__": summary,
        "__ASSIGNMENT__": assignment,
        "__BADGE__": badge,
        "__ROUTE_JSON__": _json_for_script(route),
        "__START_JSON__": _json_for_script({"lat": start[0], "lon": start[1]}),
        "__STOPS_JSON__": _json_for_script(stop_rows),
    }
    for key, value in replacements.items():
        html = html.replace(key, value)

    path = Path(
        output_path
        or Path(tempfile.gettempdir()) / f"courier_route_{courier_id}.html"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")

    if open_browser:
        try:
            webbrowser.open(path.resolve().as_uri())
        except Exception:
            # В headless-окружении браузера может не быть — просто оставим файл.
            pass

    return path
