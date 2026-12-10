// MedVault service worker: caches only the app shell. API responses (patient
// data, images) are never cached so nothing decrypted lingers on the device.
const CACHE = "medvault-shell-v5";
const SHELL = ["/", "/static/app.js", "/static/labs.js", "/static/dental.js", "/static/vaccines.js", "/static/vitals.js", "/static/styles.css", "/static/icon.svg", "/manifest.webmanifest"];
self.addEventListener("install", e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL))); self.skipWaiting(); });
self.addEventListener("activate", e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))); self.clients.claim(); });
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin || u.pathname.startsWith("/api/")) return;
  e.respondWith(fetch(e.request).then(r => { const c = r.clone(); caches.open(CACHE).then(cc => cc.put(e.request, c)); return r; }).catch(() => caches.match(e.request)));
});
