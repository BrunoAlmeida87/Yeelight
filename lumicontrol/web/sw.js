// Service worker: guarda a interface para abrir rapidamente (a API nunca é armazenada)
const CACHE = "lumicontrol-v1.0.1";
const SHELL = ["./", "index.html", "css/app.css", "js/app.js", "js/api.js", "js/store.js", "js/ui.js", "js/icons.js",
  "js/color.js", "js/theme.js", "js/components.js", "js/views/common.js", "js/views/home.js", "js/views/devices.js",
  "js/views/rooms.js", "js/views/scenes.js", "js/views/automations.js", "js/views/diagnostics.js",
  "js/views/settings.js", "js/views/editors.js", "assets/logo.svg", "favicon.svg", "manifest.webmanifest"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api") || url.pathname === "/ws") return;
  // rede primeiro (sempre a versão mais nova), cache como alternativa offline
  e.respondWith(fetch(e.request).then((res) => {
    const copy = res.clone();
    if (res.ok) caches.open(CACHE).then((c) => c.put(e.request, copy));
    return res;
  }).catch(() => caches.match(e.request)));
});
