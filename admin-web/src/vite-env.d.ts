/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_YANDEX_MAPS_API_KEY?: string;
  readonly VITE_PROXY_TARGET?: string;
  readonly VITE_WS_PROXY_TARGET?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}

interface Window {
  // Яндекс.Карты JS API 2.1 подключаются скриптом и доступны как window.ymaps.
  ymaps?: any;
}
