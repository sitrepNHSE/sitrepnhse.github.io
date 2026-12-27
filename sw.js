/* SEROC Live root service worker (v2).
   - Pages (navigations): network-first. Every successful load is saved; if the network fails,
     the last saved copy is shown with an "Offline – showing last saved copy" banner.
     If there is no saved copy, /offline.html is shown.
   - JSON data: network only, never answered from a cache, so data is never stale silently.
     (If offline, the page's own "could not load" handling applies.)
   - /incident-map/ is left entirely to its own service worker (scope /incident-map/).
   - Other files (scripts, icons, map tiles, CDNs): not handled, normal browser loading. */
const VERSION = "seroc-live-root-v2";
const PAGES = VERSION + "-pages";
const OFFLINE_URL = "/offline.html";
const BANNER_ID = "seroc-offline-banner";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(PAGES).then((c) => c.addAll([new Request(OFFLINE_URL, { cache: "reload" }), new Request("/icons/icon-192.png", { cache: "reload" })])).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(
      // only touch this worker's own caches; never the incident map's nh-se-plotting-* caches
      keys.filter((k) => k.startsWith("seroc-live-root-") && k !== PAGES).map((k) => caches.delete(k))
    )).then(() => self.clients.claim())
  );
});

function bannerHtml(savedAt) {
  let when = "";
  if (savedAt) {
    try {
      when = " (saved " + new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(new Date(savedAt)) + " UK time)";
    } catch (e) {}
  }
  return '<div id="' + BANNER_ID + '" role="status" style="position:sticky;top:0;z-index:2147483647;background:#ffc400;color:#111;font:700 14px/1.3 -apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;text-align:center;padding:calc(8px + env(safe-area-inset-top,0px)) 10px 8px;box-shadow:0 2px 8px rgba(0,0,0,.4)">Offline \u2013 showing last saved copy' + when + '</div>';
}

async function withBanner(resp) {
  const type = resp.headers.get("content-type") || "";
  if (!type.includes("text/html")) return resp;
  let html = await resp.text();
  if (!html.includes('id="' + BANNER_ID + '"')) {
    const b = bannerHtml(resp.headers.get("x-seroc-saved-at"));
    html = /<body[^>]*>/i.test(html) ? html.replace(/<body[^>]*>/i, (m) => m + b) : b + html;
  }
  const h = new Headers(resp.headers);
  h.delete("content-encoding"); h.delete("content-length");
  h.set("content-type", "text/html; charset=utf-8");
  return new Response(html, { status: 200, headers: h });
}

async function savePage(cache, req, resp) {
  const h = new Headers(resp.headers);
  h.set("x-seroc-saved-at", new Date().toISOString());
  const body = await resp.clone().blob();
  // cache.put() rejects navigation requests, so store under the plain URL
  await cache.put(req.url, new Response(body, { status: resp.status, statusText: resp.statusText, headers: h }));
}

async function handlePage(req) {
  const cache = await caches.open(PAGES);
  try {
    const resp = await fetch(req.url, { cache: "no-store", credentials: "same-origin", redirect: "follow" });
    if (resp && resp.ok && resp.type === "basic") {
      try { await savePage(cache, req, resp); } catch (e) { console.warn("SEROC SW: could not save page", e); }
    }
    return resp;
  } catch (e) {
    const cached = await cache.match(req.url);
    if (cached) return withBanner(cached);
    const off = await cache.match(OFFLINE_URL);
    return off || new Response("Offline", { status: 503, headers: { "content-type": "text/plain" } });
  }
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname === "/incident-map" || url.pathname.startsWith("/incident-map/")) return;
  if (req.mode === "navigate") {
    event.respondWith(handlePage(req));
  }
  // everything else, including JSON data: default network loading
});
