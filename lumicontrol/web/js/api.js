// Cliente da API REST + WebSocket (com modo demonstração para o GitHub Pages)

export class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

let demo = null;
export const isDemo = () => !!window.LUMI_DEMO;

async function demoBackend() {
  if (!demo) demo = await import("./demo.js");
  return demo;
}

export async function api(method, path, body) {
  if (isDemo()) {
    const d = await demoBackend();
    return d.handle(method, path, body);
  }
  const opts = { method, headers: {}, credentials: "same-origin" };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch("/api" + path, opts);
  } catch {
    throw new ApiError(0, "Sem conexão com o servidor LumiControl.");
  }
  const ct = res.headers.get("content-type") || "";
  const data = ct.includes("json") ? await res.json().catch(() => ({})) : await res.text();
  if (!res.ok) {
    let msg = (data && data.detail) || res.statusText;
    if (Array.isArray(msg)) msg = msg.map((e) => `${(e.loc || []).slice(-1)[0] || ""}: ${e.msg}`).join("; ");
    if (res.status === 401) window.dispatchEvent(new CustomEvent("lumi:unauthorized"));
    throw new ApiError(res.status, msg);
  }
  return data;
}

export const get = (p) => api("GET", p);
export const post = (p, b = {}) => api("POST", p, b);
export const put = (p, b) => api("PUT", p, b);
export const patch = (p, b) => api("PATCH", p, b);
export const del = (p) => api("DELETE", p);

/** Conexão WebSocket com reconexão automática. */
export class Live {
  constructor(onEvent, onStatus) {
    this.onEvent = onEvent;
    this.onStatus = onStatus;
    this.retry = 0;
    this.ws = null;
    this.closed = false;
  }

  async start() {
    if (isDemo()) {
      const d = await demoBackend();
      d.subscribe(this.onEvent);
      this.onStatus("open");
      return;
    }
    this.connect();
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible" && (!this.ws || this.ws.readyState > 1)) this.connect(true);
    });
  }

  connect(now = false) {
    if (this.closed) return;
    clearTimeout(this.timer);
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    this.ws = ws;
    this.onStatus(this.retry ? "reconnecting" : "connecting");
    ws.onopen = () => {
      const wasRetry = this.retry > 0;
      this.retry = 0;
      this.onStatus("open", wasRetry);
      this.ping = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25000);
    };
    ws.onmessage = (m) => {
      try { this.onEvent(JSON.parse(m.data)); } catch (e) { console.error(e); }
    };
    ws.onclose = (ev) => {
      clearInterval(this.ping);
      if (ev.code === 4401) { window.dispatchEvent(new CustomEvent("lumi:unauthorized")); return; }
      this.retry++;
      this.onStatus("reconnecting");
      const delay = Math.min(15000, 600 * 2 ** Math.min(this.retry, 5));
      this.timer = setTimeout(() => this.connect(), now ? 200 : delay);
    };
    ws.onerror = () => ws.close();
  }
}
