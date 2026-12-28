// Plan lekcji LO XIII – praca offline.
// Strona z planem: z internetu, gdy jest (od razu najnowsze dane);
// bez internetu – ostatnia wersja zapisana na telefonie.
const CACHE = "plan-lo13-v4";
const CORE = ["./", "./index.html", "./info.html", "./admin.html", "./admin.webmanifest", "./admin-icon-192.png", "./admin-icon-512.png", "./manifest.webmanifest", "./icon-192.png", "./icon-512.png", "./apple-touch-icon.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(CORE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  const font = url.hostname === "fonts.googleapis.com" || url.hostname === "fonts.gstatic.com";
  if (url.origin !== self.location.origin && !font) return;
  if (url.pathname.includes("/data/")) return;   // listy dla panelu – zawsze z internetu
  const isIndex = url.origin === self.location.origin && (url.pathname.endsWith("/") || url.pathname.endsWith("/index.html"));
  const page = req.mode === "navigate" || isIndex || url.pathname.endsWith(".html");

  e.respondWith(caches.open(CACHE).then(async cache => {
    const key = isIndex ? "./index.html" : (page ? url.origin + url.pathname : req);
    if (page) {
      // Strona z planem: najpierw internet (zawsze najnowsza wersja, z pominięciem pamięci przeglądarki),
      // a jeśli internetu nie ma albo jest bardzo wolny (4 s) – wersja zapisana na telefonie.
      const net = fetch(new Request(req.url, { cache: "no-store" })).then(res => {
        if (res && res.ok) cache.put(key, res.clone());
        return res;
      });
      const timeout = new Promise(r => setTimeout(() => r(null), 4000));
      const res = await Promise.race([net.catch(() => null), timeout]);
      if (res && res.ok) return res;
      const cached = await cache.match(key);
      if (cached) return cached;
      return (await net.catch(() => null)) || new Response("Brak internetu, a strona nie była jeszcze zapisana na tym urządzeniu.", { status: 503, headers: { "Content-Type": "text/plain; charset=utf-8" } });
    }
    // Ikony, czcionki: z pamięci, w tle odświeżane.
    const cached = await cache.match(key);
    const network = fetch(req).then(res => {
      if (res && (res.ok || res.type === "opaque")) cache.put(key, res.clone());
      return res;
    }).catch(() => null);
    if (cached) { e.waitUntil(network); return cached; }
    return (await network) || new Response("", { status: 504 });
  }));
});
