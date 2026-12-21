// Pace DASH segments so the player measures the selected throughput trace.
// The upstream file is fetched at full speed. The response is held until the
// reserved window ends, so parallel requests share one trace instead of each
// getting the whole link.

let session = null;

function kbpsAt(seconds) {
  const rows = session.trace;
  for (let i = 0; i < rows.length; i += 1) {
    if (seconds < rows[i].until) return rows[i].kbps;
  }
  return rows[rows.length - 1].kbps;
}

function reserve(byteLength) {
  const now = performance.now();
  if (session.t0 == null) {
    session.t0 = now;
    session.nextFree = now;
  }
  const start = Math.max(now, session.nextFree);
  const kbps = Math.max(80, kbpsAt((start - session.t0) / 1000));
  const dur = (byteLength * 8) / kbps;
  session.nextFree = start + dur;
  return start + dur;
}

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("message", (event) => {
  const data = event.data || {};
  if (data.type === "reset") {
    session = { t0: null, nextFree: 0, trace: data.trace };
  }
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (!url.pathname.endsWith(".m4s")) return;
  if (event.request.headers.get("X-Pace-Bypass") === "1") return;
  if (!session || !session.trace) return;
  event.respondWith(pace(event.request));
});

async function pace(request) {
  const upstream = new Request(request.url, { headers: { "X-Pace-Bypass": "1" }, cache: "no-store" });
  const response = await fetch(upstream);
  if (!response.ok) return response;
  const payload = await response.arrayBuffer();
  const clients = await self.clients.matchAll({ includeUncontrolled: true });
  clients.forEach((client) => {
    client.postMessage({ type: "fetched", url: request.url, bytes: payload.byteLength });
  });
  const readyAt = reserve(payload.byteLength);
  const wait = readyAt - performance.now();
  if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
  const headers = new Headers(response.headers);
  headers.set("Content-Length", String(payload.byteLength));
  headers.set("Cache-Control", "no-store");
  if (!headers.get("Content-Type")) headers.set("Content-Type", "video/iso.segment");
  return new Response(payload, { status: 200, headers });
}
