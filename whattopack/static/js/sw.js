// Keeps the trips you opened readable without a connection. Everything comes from the
// server first; the copy is only used when the server does not answer.
const CACHE = "whattopack-1";
const PATIENCE = 5000;

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(Promise.all([
  self.clients.claim(),
  caches.open(CACHE).then((cache) => fetch("/trips").then((response) => keep(cache, "/trips", response))).catch(() => {}),  // the start page
])));

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== location.origin) return;
  if (!/^\/(trips(\/\d+)?|api\/trips\/\d+\/state|static\/.*)$/.test(url.pathname)) return;
  event.respondWith(answer(event, url.pathname));
});

async function keep(cache, path, response) {
  if (response.ok && !response.redirected) await cache.put(path, response.clone());  // not the sign-in page
  else if (response.status === 404) await cache.delete(path);
  return response;
}

async function answer(event, path) {
  const cache = await caches.open(CACHE);
  const network = fetch(event.request).then((response) => keep(cache, path, response));
  event.waitUntil(network.catch(() => {}));
  const copy = await cache.match(path);
  if (!copy) return network;
  const headers = new Headers(copy.headers);
  headers.set("X-From-Cache", "1");
  const kept = new Response(copy.body, { status: copy.status, headers });
  const late = new Promise((resolve) => setTimeout(resolve, PATIENCE, kept));
  // A gateway error means the app itself is not running.
  return Promise.race([network.then((r) => (r.status >= 502 ? kept : r), () => kept), late]);
}
