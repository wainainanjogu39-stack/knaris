// Offline shell for the field app: caches the app files; API calls are never cached (field records queue in IndexedDB instead).
const CACHE = "knaris-shell-v4";
const SHELL = ["./", "index.html", "styles.css", "boot.js", "config.js", "manifest.webmanifest", "icon.svg", "src/core.js", "src/pages.js", "src/ops.js", "src/tools.js", "src/pages2.js", "src/public.js", "src/field.js", "src/trust.js", "src/legal.js", "src/connect.js", "src/hardware.js", "src/app.js",
  "vendor/react.production.min.js", "vendor/react-dom.production.min.js", "vendor/leaflet.js", "vendor/leaflet.css"];
self.addEventListener("install", (e) => { e.waitUntil(caches.open(CACHE).then((c) => Promise.all(SHELL.map((u) => c.add(u).catch(() => {})))).then(() => self.skipWaiting())); });
self.addEventListener("activate", (e) => { e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.pathname.includes("/api/") || u.origin !== location.origin) return;
  e.respondWith(fetch(e.request).then((r) => { if (r.ok) { const copy = r.clone(); caches.open(CACHE).then((c) => c.put(e.request, copy)); } return r; }).catch(() => caches.match(e.request).then((m) => m || caches.match("index.html"))));
});
