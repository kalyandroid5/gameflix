// Service worker: lets the app open offline and always try the network first for fresh data.
const V = "gf-/*VERSION*/";
const SHELL = ["./", "index.html", "manifest.webmanifest", "icon-192.png", "icon-512.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(V).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k.startsWith("gf-") && k !== V && k !== "gf-img").map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

async function trim(cache) {
  const keys = await cache.keys();
  if (keys.length > 300) await cache.delete(keys[0]);
}

self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin === location.origin) {
    // Our own files: network first (so new game data arrives), cache if offline.
    e.respondWith(
      fetch(req)
        .then(res => {
          if (res.ok) { const copy = res.clone(); caches.open(V).then(c => c.put(req, copy)); }
          return res;
        })
        .catch(() => caches.match(req).then(r => r || caches.match("index.html")))
    );
  } else if (req.destination === "image") {
    // Cover pictures: show the saved copy at once, refresh it in the background.
    e.respondWith(
      caches.open("gf-img").then(async c => {
        const hit = await c.match(req);
        const net = fetch(req).then(res => { c.put(req, res.clone()).then(() => trim(c)); return res; }).catch(() => hit);
        return hit || net;
      })
    );
  }
});
