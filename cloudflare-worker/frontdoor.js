// Memora Front Door: a fixed workers.dev address that forwards saves to your computer through a free Cloudflare Quick Tunnel.
// Queues incoming links in KV when your computer is asleep/offline; memora_online.py drains them on wake.
const enc = new TextEncoder();
const TUNNEL = /^https:\/\/[a-z0-9-]+\.trycloudflare\.com$/;
const DAY = 86400;

function same(a, b) {
  const x = enc.encode(String(a || "")), y = enc.encode(String(b || ""));
  return x.byteLength === y.byteLength && crypto.subtle.timingSafeEqual(x, y);
}

function jsonResp(payload, status = 200, corsHeaders = {}) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...corsHeaders },
  });
}

export default {
  async fetch(req, env) {
    const corsHeaders = {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization, X-Memora-Key",
    };

    if (req.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders });
    }

    const url = new URL(req.url);
    const key = req.headers.get("X-Memora-Key") || "";

    if (url.pathname === "/health" && req.method === "GET") {
      const origin = await env.KV.get("origin");
      const listed = await env.KV.list({ prefix: "queue:" });
      return jsonResp({
        ok: true,
        service: "Memora Front Door",
        origin_registered: Boolean(origin),
        queued: listed.keys.length,
      }, 200, corsHeaders);
    }

    if (!env.MEMORA_KEY || !same(key, env.MEMORA_KEY)) {
      return jsonResp({ ok: false, error: "Forbidden" }, 403, corsHeaders);
    }

    if (url.pathname === "/_memora/origin" && req.method === "POST") {
      const body = await req.json().catch(() => ({}));
      const origin = String(body.origin || "").trim();
      if (!TUNNEL.test(origin)) {
        return jsonResp({ ok: false, error: "Invalid tunnel URL" }, 400, corsHeaders);
      }
      await env.KV.put("origin", origin);
      await env.KV.put("origin_seen", String(Date.now()));
      return jsonResp({ ok: true }, 200, corsHeaders);
    }

    if (url.pathname === "/_memora/queue" && req.method === "GET") {
      const listed = await env.KV.list({ prefix: "queue:" });
      const items = [];
      for (const k of listed.keys) {
        const raw = await env.KV.get(k.name);
        if (!raw) continue;
        try {
          items.push({ key: k.name, payload: JSON.parse(raw) });
        } catch {
          items.push({ key: k.name, payload: raw });
        }
      }
      return jsonResp({ ok: true, items }, 200, corsHeaders);
    }

    if (url.pathname === "/_memora/queue" && req.method === "DELETE") {
      const body = await req.json().catch(() => ({}));
      const qk = String(body.key || "");
      if (!qk.startsWith("queue:")) {
        return jsonResp({ ok: false, error: "Invalid queue key" }, 400, corsHeaders);
      }
      await env.KV.delete(qk);
      return jsonResp({ ok: true }, 200, corsHeaders);
    }

    if (url.pathname === "/api/save" && req.method === "POST") {
      const rawBody = await req.text();
      let parsed = {};
      try {
        parsed = rawBody.trim() ? JSON.parse(rawBody) : {};
      } catch {
        return jsonResp({ ok: false, error: "Invalid JSON" }, 400, corsHeaders);
      }

      if (!String(parsed.url || "").trim()) {
        return jsonResp({ ok: false, error: "Missing URL" }, 400, corsHeaders);
      }

      const origin = await env.KV.get("origin");
      if (origin) {
        try {
          const resp = await fetch(origin + "/api/save", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-Memora-Key": env.MEMORA_KEY,
            },
            body: rawBody,
            signal: AbortSignal.timeout(10000),
          });
          if (![502, 503, 504, 530].includes(resp.status) && !resp.headers.get("cf-error-code")) {
            const text = await resp.text();
            return new Response(text, {
              status: resp.status,
              headers: { "Content-Type": resp.headers.get("Content-Type") || "application/json", ...corsHeaders },
            });
          }
        } catch {
          // Fall through to KV queue
        }
      }

      const qKey = `queue:${Date.now()}_${crypto.randomUUID().slice(0, 8)}`;
      await env.KV.put(qKey, rawBody, { expirationTtl: 7 * DAY });
      return jsonResp({
        ok: true,
        status: "queued_for_mac",
        key: qKey,
        message: "Mac offline; saved in queue and will process automatically on wake.",
      }, 200, corsHeaders);
    }

    return jsonResp({ ok: false, error: "Forbidden" }, 403, corsHeaders);
  },
};
