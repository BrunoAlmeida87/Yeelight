// Backend simulado, executado inteiramente no navegador, para a demonstração no GitHub Pages.
// Nenhuma lâmpada real é controlada: os dispositivos são FICTÍCIOS e o estado vive apenas na memória
// desta aba (é reiniciado ao recarregar a página). Reproduz o formato das respostas da API real.
import DATA from "./demo-data.js";
import { ApiError } from "./api.js";
import { hexToRgb, hsvToRgb, rgbToHex, rgbToHsv } from "./color.js";

const clone = (o) => structuredClone(o);
const now = () => Date.now() / 1000;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const latency = () => 90 + Math.random() * 160; // simula ida e volta pela rede local

const subs = new Set();
let seq = 0;
const logs = [];

function log(level, logger, message) {
  logs.push({ seq: ++seq, ts: now(), level, logger, message });
  if (logs.length > 500) logs.shift();
}

// ------------------------------------------------------------------ estado inicial
const db = {
  settings: clone(DATA.settings),
  devices: new Map(),
  rooms: [
    { id: 1, name: "Sala", icon: "sofa", position: 0 },
    { id: 2, name: "Quarto", icon: "bed", position: 1 },
    { id: 3, name: "Área externa", icon: "balcony", position: 2 },
  ],
  groups: [],
  scenes: clone(DATA.scenes),
  automations: [],
  ids: { room: 3, group: 1, scene: 0, automation: 0 },
  started: now(),
};

const ROOM_OF = ["1", "2", "1", "2", "2", "3"];
DATA.devices.forEach((d, i) => {
  const dev = clone(d);
  dev.room_id = Number(ROOM_OF[i] || 1);
  dev.favorite = i < 3;
  dev.position = i;
  dev.last_seen = now();
  if (i === 0) Object.assign(dev.state, { power: true, brightness: 70, color_mode: "ct", color_temp: 3200 });
  if (i === 2) Object.assign(dev.state, { power: true, brightness: 55, color_mode: "rgb", rgb: "#3a86ff", hue: 217, saturation: 77 });
  if (i === 5) { dev.status = "offline"; dev.last_error = "sem resposta (simulado)"; }
  db.devices.set(dev.id, dev);
});
db.ids.scene = Math.max(0, ...db.scenes.map((s) => s.id));
db.groups.push({ id: 1, name: "Luzes de leitura", icon: "book", position: 0,
  device_ids: [...db.devices.keys()].filter((_, i) => i === 1 || i === 4) });

const ids = [...db.devices.keys()];
const atTime = (t, days) => ({ type: "time", time: t, days });
db.automations = [
  { id: 1, name: "Despertar suave", enabled: true, trigger: atTime("06:40", [0, 1, 2, 3, 4]),
    actions: [{ type: "effect", target: { type: "room", id: 2 }, effect: "sunrise", duration_s: 900 }] },
  { id: 2, name: "Acender a varanda ao anoitecer", enabled: true, trigger: atTime("18:15", [0, 1, 2, 3, 4, 5, 6]),
    actions: [{ type: "power", target: { type: "room", id: 3 }, on: true }] },
  { id: 3, name: "Boa noite", enabled: false, trigger: atTime("23:30", [6, 0, 1, 2, 3]),
    actions: [{ type: "ramp", target: { type: "all" }, brightness: 1, duration_s: 600 },
      { type: "delay", seconds: 5 }, { type: "power", target: { type: "all" }, on: false }] },
].map((a) => ({ ...a, paused_until: null, last_run: null, last_result: null, created_at: now() }));
db.ids.automation = 3;

log("INFO", "lumicontrol", "Demonstração iniciada — dispositivos simulados no navegador");
log("INFO", "lumicontrol.yeelight", `Descoberta: ${db.devices.size} dispositivo(s) simulado(s)`);
log("WARNING", "lumicontrol.yeelight", `${[...db.devices.values()].find((d) => d.status === "offline")?.name}: sem resposta — nova tentativa em 30 s`);

// ------------------------------------------------------------------ eventos
function summary() {
  const devs = [...db.devices.values()];
  return {
    total: devs.length,
    online: devs.filter((d) => d.status === "online").length,
    offline: devs.filter((d) => d.status === "offline").length,
    on: devs.filter((d) => d.status === "online" && d.state.power).length,
    simulated: devs.length,
  };
}

function publish(type, data, withSummary = false) {
  const ev = { type, data: clone(data) };
  if (withSummary) ev.summary = summary();
  for (const fn of subs) setTimeout(() => fn(ev), 0);
}

export function subscribe(fn) {
  subs.add(fn);
  setTimeout(() => fn({ type: "hello", data: { version: DATA.version, summary: summary() } }), 0);
}

// ------------------------------------------------------------------ automações
function nextRun(a) {
  if (!a.enabled) return null;
  if (a.paused_until && a.paused_until > now()) return null;
  const t = a.trigger;
  if (t.type === "once") {
    const ts = new Date(t.at).getTime() / 1000;
    return ts > now() ? ts : null;
  }
  const [h, m] = t.time.split(":").map(Number);
  const d = new Date();
  for (let i = 0; i < 8; i++) {
    const c = new Date(d.getFullYear(), d.getMonth(), d.getDate() + i, h, m, 0);
    const wd = (c.getDay() + 6) % 7; // 0 = segunda
    if (c > d && t.days.includes(wd)) return c.getTime() / 1000;
  }
  return null;
}
const describe = (a) => ({ ...clone(a), next_run: nextRun(a), running: false });
const automations = () => db.automations.map(describe);

// ------------------------------------------------------------------ dispositivos
const has = (d, cap) => d.capabilities.includes(cap);

class Fail extends Error { constructor(msg, kind = "error") { super(msg); this.kind = kind; } }

function validateCommand(c) {
  const keys = ["power", "toggle", "brightness", "color_temp", "rgb", "hue", "saturation"];
  if (!keys.some((k) => c[k] !== undefined && c[k] !== null && c[k] !== false)) throw new ApiError(400, "Comando vazio.");
  if (c.brightness != null && (c.brightness < 1 || c.brightness > 100)) throw new ApiError(422, "brightness: deve estar entre 1 e 100");
  if (c.rgb != null && !/^#[0-9a-fA-F]{6}$/.test(c.rgb)) throw new ApiError(422, "rgb: formato #rrggbb");
}

function applyState(d, c) {
  if (d.status !== "online") throw new Fail("dispositivo offline", "offline");
  const s = d.state;
  if (c.brightness != null && !has(d, "brightness")) throw new Fail("não suportado por este modelo", "unsupported");
  if (c.color_temp != null && !has(d, "color_temp")) throw new Fail("este modelo não ajusta temperatura de cor", "unsupported");
  if (c.rgb != null && !has(d, "rgb")) throw new Fail("este modelo não suporta cores", "unsupported");
  if (c.hue != null && !has(d, "hsv")) throw new Fail("este modelo não suporta cores", "unsupported");
  if (c.toggle) s.power = !s.power;
  if (c.power != null) s.power = c.power;
  if (c.brightness != null) s.brightness = c.brightness;
  if (c.color_temp != null) {
    s.color_temp = Math.min(d.ct_max, Math.max(d.ct_min, c.color_temp));
    s.color_mode = "ct";
  }
  if (c.rgb != null) {
    s.rgb = c.rgb.toLowerCase();
    const [h, sat] = rgbToHsv(...hexToRgb(s.rgb));
    s.hue = Math.round(h) % 360; s.saturation = Math.round(sat * 100);
    s.color_mode = "rgb";
  }
  if (c.hue != null) {
    s.hue = c.hue; s.saturation = c.saturation ?? 100;
    s.rgb = rgbToHex(...hsvToRgb(s.hue, s.saturation / 100, 1));
    s.color_mode = "hsv";
  }
  if (c.power === false || c.rgb != null || c.hue != null || c.color_temp != null) d.effect = null;
  if ((c.rgb != null || c.hue != null || c.color_temp != null) && c.power == null && !s.power) s.power = true;
}

async function command(d, c) {
  const started = performance.now();
  await sleep(latency());
  try {
    applyState(d, c);
    d.last_seen = now();
    publish("device_state", { id: d.id, state: d.state, changes: {}, source: "command", effect: d.effect }, true);
    const r = { id: d.id, ok: true, state: clone(d.state), elapsed_ms: Math.round(performance.now() - started) };
    publish("command_result", r);
    return r;
  } catch (e) {
    log("WARNING", "lumicontrol.hub", `Comando para ${d.name} falhou: ${e.message}`);
    const r = { id: d.id, ok: false, error: e.message, kind: e.kind || "error" };
    publish("command_result", r);
    return r;
  }
}

function adapt(d, c) {
  const out = { ...c };
  if (c.rgb != null && !has(d, "rgb")) { out.rgb = null; if (has(d, "color_temp")) out.color_temp = d.ct_min; }
  if (c.hue != null && !has(d, "hsv")) { out.hue = out.saturation = null; }
  if (out.color_temp != null && !has(d, "color_temp")) out.color_temp = null;
  if (c.brightness != null && !has(d, "brightness")) out.brightness = null;
  const empty = !["power", "toggle", "brightness", "color_temp", "rgb", "hue"].some((k) => out[k] != null && out[k] !== false);
  return empty ? { power: true, transition_ms: c.transition_ms } : out;
}

function many(results) {
  const failed = results.filter((r) => !r.ok).length;
  return { ok: failed === 0, results, succeeded: results.length - failed, failed };
}

function resolve(t = { type: "all" }) {
  let devs = [...db.devices.values()];
  if (t.type === "favorites") devs = devs.filter((d) => d.favorite);
  else if (t.type === "room") devs = devs.filter((d) => d.room_id === t.id);
  else if (t.type === "group") {
    const g = db.groups.find((x) => x.id === t.id);
    devs = (g?.device_ids || []).map((i) => db.devices.get(i)).filter(Boolean);
  } else if (t.type === "devices") devs = (t.ids || []).map((i) => db.devices.get(i)).filter(Boolean);
  return devs.sort((a, b) => a.position - b.position || a.name.localeCompare(b.name));
}

async function effect(d, e) {
  await sleep(latency());
  let r;
  if (d.status !== "online") r = { id: d.id, ok: false, error: "dispositivo offline", kind: "offline" };
  else if (e.effect !== "stop" && !has(d, "flow") && !["sunrise", "sunset", "fade_off"].includes(e.effect)) {
    r = { id: d.id, ok: false, error: "este modelo não suporta efeitos de luz", kind: "unsupported" };
  } else {
    d.effect = e.effect === "stop" ? null : e.effect;
    if (d.effect) d.state.power = !["sunset", "fade_off"].includes(d.effect) || d.state.power;
    if (d.effect === "fade_off") {
      // demonstração acelerada: apaga em poucos segundos
      setTimeout(() => {
        if (d.effect !== "fade_off") return;
        d.effect = null; d.state.power = false;
        publish("device_state", { id: d.id, state: d.state, changes: {}, source: "effect", effect: null }, true);
      }, 4000);
    }
    publish("device_state", { id: d.id, state: d.state, changes: {}, source: "effect", effect: d.effect }, true);
    r = { id: d.id, ok: true, effect: d.effect };
  }
  publish("command_result", r);
  return r;
}

async function applyScene(scene) {
  const target = scene.target || { type: "all" };
  const states = scene.device_states || {};
  let devs = resolve(target);
  if (target.type === "all" && Object.keys(states).length && !scene.default_state) {
    devs = Object.keys(states).map((i) => db.devices.get(i)).filter(Boolean);
  }
  const jobs = devs.map((d) => {
    const entry = { ...(states[d.id] || scene.default_state || {}) };
    if (!Object.keys(entry).length) return null;
    const eff = entry.effect;
    delete entry.effect; delete entry.duration_s;
    if (eff && !has(d, "flow") && !["sunrise", "sunset", "fade_off"].includes(eff)) {
      return command(d, { power: true, brightness: entry.brightness || 100 });
    }
    if (eff) return effect(d, { effect: eff });
    return command(d, adapt(d, entry));
  }).filter(Boolean);
  const r = many(await Promise.all(jobs));
  publish("scene_applied", { id: scene.id, name: scene.name, ok: r.ok, failed: r.failed });
  log("INFO", "lumicontrol.hub", `Cena "${scene.name}" aplicada (${r.succeeded} ok, ${r.failed} falha(s))`);
  return r;
}

function snapshot(devs) {
  const snap = {};
  for (const d of devs) {
    const s = d.state;
    const e = { power: !!s.power };
    if (s.power) {
      if (s.brightness) e.brightness = s.brightness;
      if (s.color_mode === "rgb" && has(d, "rgb")) e.rgb = s.rgb;
      else if (s.color_mode === "hsv" && has(d, "hsv")) { e.hue = s.hue; e.saturation = s.saturation; }
      else if (s.color_temp && has(d, "color_temp")) e.color_temp = s.color_temp;
    }
    snap[d.id] = e;
  }
  return snap;
}

// ------------------------------------------------------------------ utilidades
function need(item, what) { if (!item) throw new ApiError(404, `${what} não encontrado(a).`); return item; }
const pub = (kind) => {
  const data = { rooms: db.rooms, groups: db.groups, scenes: db.scenes }[kind];
  publish(kind, kind === "automations" ? automations() : data);
};
const deviceDict = (d) => ({ ...clone(d), pending: 0 });

function diagnostics() {
  const devices = [...db.devices.values()].map((d) => ({
    id: d.id, name: d.name, host: d.host, port: d.port, model: d.model, firmware: d.firmware, status: d.status,
    simulated: true, tcp: d.status === "online" ? { ok: true, ms: Math.round(d.latency_ms * 10) / 10 } : { ok: false, error: "tempo esgotado" },
    same_subnet: true, latency_ms: d.status === "online" ? d.latency_ms : null, last_error: d.last_error,
    capabilities: d.capabilities,
    unsupported: ["set_ct_abx", "set_rgb", "set_hsv", "set_scene", "start_cf", "stop_cf"]
      .filter((m) => !d.support.includes(m)),
    issues: d.status === "online" ? [] : ["Sem resposta via TCP. Verifique se está ligada na energia e com o Controle LAN ativo."],
  }));
  const off = devices.filter((d) => d.status !== "online").length;
  return {
    generated_at: now(), version: DATA.version,
    system: { platform: "Navegador (demonstração)", python: "—", hostname: "demo", primary_ip: "192.0.2.10",
      bind_host: "127.0.0.1", port: 8765, lan_access: false, simulation: true },
    interfaces: [{ name: "Wi-Fi", description: "Wi-Fi", ip: "192.0.2.10", prefix: 24, network: "192.0.2.0/24",
      private: true, loopback: false, link_local: false, usable: true }],
    checks: [
      { id: "interfaces", title: "Interfaces de rede", status: "ok", detail: "Wi-Fi: 192.0.2.10/24 (endereço fictício)", hint: "" },
      { id: "udp", title: "Comunicação UDP", status: "ok", detail: "Socket UDP criado com sucesso.", hint: "" },
      { id: "listener", title: "Escuta de anúncios (UDP 1982)", status: "ok", detail: "Ativa (simulada).", hint: "" },
      { id: "multicast", title: "Busca multicast 239.255.255.250:1982", status: "ok", detail: `${devices.length - off} resposta(s) em 41 ms (simulado).`, hint: "" },
      { id: "tcp", title: "Comunicação TCP com dispositivos", status: off ? "warn" : "ok",
        detail: `${devices.length - off} de ${devices.length} dispositivo(s) acessíveis.`,
        hint: off ? "Dispositivos sem resposta podem estar desligados no interruptor ou fora da rede." : "" },
      { id: "simulation", title: "Demonstração", status: "info", detail: "Todos os dados desta página são fictícios e gerados no navegador.", hint: "" },
    ],
    devices, help: DATA.help.lan_control,
  };
}

// ------------------------------------------------------------------ roteador
const routes = [];
const route = (method, pattern, fn) => routes.push({ method, re: new RegExp(`^${pattern}$`), fn });

route("GET", "/health", () => ({ ok: true, version: DATA.version }));
route("GET", "/auth/status", () => ({ authenticated: true, local: true, password_set: false, lan_enabled: false, version: DATA.version }));
route("POST", "/auth/(login|logout|revoke-all)", () => ({ ok: true }));
route("POST", "/auth/password", () => { throw new ApiError(400, "Indisponível na demonstração."); });
route("GET", "/bootstrap", () => ({
  version: DATA.version, settings: clone(db.settings), devices: [...db.devices.values()].map(deviceDict),
  rooms: clone(db.rooms), groups: clone(db.groups), scenes: clone(db.scenes), automations: automations(),
  summary: summary(), effects: clone(DATA.effects), simulation: true,
  urls: { local: "http://localhost:8765", lan: [], lan_enabled: false },
  auth: { local: true, authenticated: true, token_hash: null }, update: null, server_time: new Date().toISOString(),
}));
route("GET", "/summary", () => summary());
route("GET", "/devices", () => [...db.devices.values()].map(deviceDict));
route("GET", "/effects", () => clone(DATA.effects));

route("PATCH", "/devices/([^/]+)", (b, [id]) => {
  const d = need(db.devices.get(id), "Dispositivo");
  if (b.name) d.name = String(b.name).trim().slice(0, 60);
  if (b.clear_room) d.room_id = null;
  else if (b.room_id != null) { need(db.rooms.find((r) => r.id === b.room_id), "Ambiente"); d.room_id = b.room_id; }
  if (b.favorite != null) d.favorite = !!b.favorite;
  publish("device_updated", deviceDict(d), true);
  return { ...deviceDict(d), warning: null };
});
route("DELETE", "/devices/([^/]+)", (b, [id]) => {
  need(db.devices.get(id), "Dispositivo");
  db.devices.delete(id);
  db.groups.forEach((g) => { g.device_ids = g.device_ids.filter((x) => x !== id); });
  publish("device_removed", { id }, true);
  return { ok: true };
});
route("POST", "/devices/reorder", (b) => {
  b.ids.forEach((id, i) => { const d = db.devices.get(id); if (d) { d.position = i; publish("device_updated", deviceDict(d)); } });
  return { ok: true };
});
route("POST", "/devices/([^/]+)/command", (b, [id]) => { validateCommand(b); return command(need(db.devices.get(id), "Dispositivo"), b); });
route("POST", "/devices/([^/]+)/effect", (b, [id]) => effect(need(db.devices.get(id), "Dispositivo"), b));
route("POST", "/devices/([^/]+)/refresh", async (b, [id]) => {
  const d = need(db.devices.get(id), "Dispositivo"); await sleep(latency());
  return d.status === "online" ? { ok: true, device: deviceDict(d) } : { ok: false, error: "dispositivo offline", device: deviceDict(d) };
});
route("POST", "/devices/([^/]+)/default", async (b, [id]) => {
  const d = need(db.devices.get(id), "Dispositivo"); await sleep(latency());
  return d.status === "online" ? { ok: true } : { ok: false, error: "dispositivo offline" };
});
route("POST", "/devices/([^/]+)/reconnect", async (b, [id]) => {
  const d = need(db.devices.get(id), "Dispositivo");
  d.status = "connecting"; publish("device_updated", deviceDict(d), true);
  setTimeout(() => {
    d.status = "online"; d.last_error = null; d.last_seen = now();
    log("INFO", "lumicontrol.yeelight", `${d.name}: conectado (simulado)`);
    publish("device_updated", deviceDict(d), true);
  }, 1500);
  return { ok: true };
});
route("POST", "/devices/([^/]+)/diagnose", async (b, [id]) => {
  const d = need(db.devices.get(id), "Dispositivo"); await sleep(latency());
  const ok = d.status === "online";
  return { host: d.host, port: d.port, tcp_ok: ok, tcp_connect_ms: ok ? d.latency_ms : null, command_ok: ok,
    response_ms: ok ? Math.round(latency()) : null, sample: ok ? [d.state.power ? "on" : "off", String(d.state.brightness)] : null,
    error: ok ? undefined : "tempo esgotado" };
});
route("POST", "/discover", async () => {
  await sleep(1200);
  const found = [...db.devices.values()].filter((d) => d.status === "online").map((d) => d.id);
  log("INFO", "lumicontrol.yeelight", `Busca manual: ${found.length} resposta(s)`);
  return { yeelight: { found, sent: 2, responses: found.length } };
});
route("POST", "/devices/manual", () => { throw new ApiError(404, "Na demonstração não é possível adicionar dispositivos por IP."); });

route("POST", "/command", async (b) => {
  validateCommand(b.command);
  const devs = resolve(b.target);
  let c = b.command;
  if (c.toggle) c = { power: !devs.some((d) => d.status === "online" && d.state.power), transition_ms: c.transition_ms };
  return many(await Promise.all(devs.map((d) => command(d, adapt(d, c)))));
});
route("POST", "/effect", async (b) => many(await Promise.all(resolve(b.target).map((d) => effect(d, b.effect)))));

// ambientes
route("POST", "/rooms", (b) => {
  const id = ++db.ids.room; db.rooms.push({ id, name: b.name.trim(), icon: b.icon || "room", position: db.rooms.length });
  pub("rooms"); return { id };
});
route("PUT", "/rooms/(\\d+)", (b, [id]) => {
  const r = need(db.rooms.find((x) => x.id === +id), "Ambiente"); r.name = b.name.trim(); r.icon = b.icon || r.icon;
  pub("rooms"); return { ok: true };
});
route("DELETE", "/rooms/(\\d+)", (b, [id]) => {
  need(db.rooms.find((x) => x.id === +id), "Ambiente");
  db.rooms = db.rooms.filter((x) => x.id !== +id);
  db.devices.forEach((d) => { if (d.room_id === +id) { d.room_id = null; publish("device_updated", deviceDict(d)); } });
  pub("rooms"); return { ok: true };
});
route("POST", "/rooms/reorder", (b) => {
  b.ids.forEach((id, i) => { const r = db.rooms.find((x) => x.id === +id); if (r) r.position = i; });
  db.rooms.sort((a, c) => a.position - c.position); pub("rooms"); return { ok: true };
});
// grupos
route("POST", "/groups", (b) => {
  const id = ++db.ids.group; db.groups.push({ id, name: b.name.trim(), icon: b.icon || "group", position: db.groups.length, device_ids: b.device_ids || [] });
  pub("groups"); return { id };
});
route("PUT", "/groups/(\\d+)", (b, [id]) => {
  const g = need(db.groups.find((x) => x.id === +id), "Grupo");
  Object.assign(g, { name: b.name.trim(), icon: b.icon || g.icon, device_ids: b.device_ids || [] });
  pub("groups"); return { ok: true };
});
route("DELETE", "/groups/(\\d+)", (b, [id]) => {
  need(db.groups.find((x) => x.id === +id), "Grupo"); db.groups = db.groups.filter((x) => x.id !== +id);
  pub("groups"); return { ok: true };
});
// cenas
const sceneData = (b) => ({ name: b.name.trim().slice(0, 40), icon: b.icon || "scene", color: b.color || "#ffb547",
  target: b.target || { type: "all" }, default_state: b.default_state || null, device_states: b.device_states || {},
  transition_ms: b.transition_ms ?? 800 });
route("POST", "/scenes", (b) => {
  if (!b.default_state && !Object.keys(b.device_states || {}).length) throw new ApiError(400, "A cena precisa de um estado padrão ou de estados por dispositivo.");
  const id = ++db.ids.scene;
  db.scenes.push({ id, builtin: false, position: db.scenes.length, created_at: now(), updated_at: now(), ...sceneData(b) });
  pub("scenes"); return { id };
});
route("PUT", "/scenes/(\\d+)", (b, [id]) => {
  const s = need(db.scenes.find((x) => x.id === +id), "Cena"); Object.assign(s, sceneData(b), { updated_at: now() });
  pub("scenes"); return { ok: true };
});
route("DELETE", "/scenes/(\\d+)", (b, [id]) => {
  need(db.scenes.find((x) => x.id === +id), "Cena"); db.scenes = db.scenes.filter((x) => x.id !== +id);
  pub("scenes"); return { ok: true };
});
route("POST", "/scenes/(\\d+)/duplicate", (b, [id]) => {
  const s = clone(need(db.scenes.find((x) => x.id === +id), "Cena"));
  const nid = ++db.ids.scene;
  db.scenes.push({ ...s, id: nid, name: `${s.name} (cópia)`.slice(0, 40), builtin: false, position: db.scenes.length });
  pub("scenes"); return { id: nid };
});
route("POST", "/scenes/(\\d+)/apply", (b, [id]) => applyScene(need(db.scenes.find((x) => x.id === +id), "Cena")));
route("POST", "/scenes/reorder", (b) => {
  b.ids.forEach((id, i) => { const s = db.scenes.find((x) => x.id === +id); if (s) s.position = i; });
  db.scenes.sort((a, c) => a.position - c.position); pub("scenes"); return { ok: true };
});
route("POST", "/scenes/capture", (b) => {
  const devs = resolve(b.target).filter((d) => d.status === "online");
  if (!devs.length) throw new ApiError(400, "Nenhum dispositivo com estado conhecido.");
  const snap = snapshot(devs);
  const data = { name: b.name.trim(), icon: b.icon || "star", color: b.color || "#ffb547",
    target: { type: "devices", ids: Object.keys(snap) }, default_state: null, device_states: snap, transition_ms: b.transition_ms ?? 800 };
  let id = b.scene_id;
  if (id != null) Object.assign(need(db.scenes.find((x) => x.id === id), "Cena"), data, { updated_at: now() });
  else { id = ++db.ids.scene; db.scenes.push({ id, builtin: false, position: db.scenes.length, created_at: now(), updated_at: now(), ...data }); }
  pub("scenes"); return { id, devices: devs.length };
});
// automações
const autoData = (b) => {
  if (!b.name?.trim()) throw new ApiError(422, "name: obrigatório");
  if (!b.actions?.length) throw new ApiError(422, "actions: informe ao menos uma ação");
  if (b.trigger?.type === "time" && !/^([01]\d|2[0-3]):[0-5]\d$/.test(b.trigger.time || "")) throw new ApiError(422, "time: formato HH:MM");
  return { name: b.name.trim(), enabled: b.enabled ?? true, trigger: b.trigger, actions: b.actions, paused_until: b.paused_until ?? null };
};
route("POST", "/automations", (b) => {
  const id = ++db.ids.automation; db.automations.push({ id, ...autoData(b), last_run: null, last_result: null, created_at: now() });
  pub("automations"); return { id };
});
route("PUT", "/automations/(\\d+)", (b, [id]) => {
  Object.assign(need(db.automations.find((x) => x.id === +id), "Automação"), autoData(b));
  pub("automations"); return { ok: true };
});
route("DELETE", "/automations/(\\d+)", (b, [id]) => {
  need(db.automations.find((x) => x.id === +id), "Automação"); db.automations = db.automations.filter((x) => x.id !== +id);
  pub("automations"); return { ok: true };
});
route("POST", "/automations/(\\d+)/enabled", (b, [id]) => {
  Object.assign(need(db.automations.find((x) => x.id === +id), "Automação"), { enabled: !!b.enabled, paused_until: null });
  pub("automations"); return { ok: true };
});
route("POST", "/automations/(\\d+)/pause", (b, [id]) => {
  const a = need(db.automations.find((x) => x.id === +id), "Automação");
  a.paused_until = b.hours ? now() + b.hours * 3600 : null;
  pub("automations"); return { ok: true, paused_until: a.paused_until };
});
route("POST", "/automations/(\\d+)/run", async (b, [id]) => {
  const a = need(db.automations.find((x) => x.id === +id), "Automação");
  (async () => {
    let failed = 0;
    for (const act of a.actions) {
      if (act.type === "delay") { await sleep(Math.min(act.seconds, 3) * 1000); continue; }
      let r;
      const devs = resolve(act.target || { type: "all" });
      if (act.type === "power") r = many(await Promise.all(devs.map((d) => command(d, { power: !!act.on }))));
      else if (act.type === "state") r = many(await Promise.all(devs.map((d) => command(d, adapt(d, act.state || {})))));
      else if (act.type === "scene") r = await applyScene(need(db.scenes.find((s) => s.id === act.scene_id), "Cena"));
      else if (act.type === "effect") r = many(await Promise.all(devs.map((d) => effect(d, { effect: act.effect }))));
      else if (act.type === "ramp") r = many(await Promise.all(devs.map((d) => command(d, adapt(d, { power: true, brightness: act.brightness || 1 })))));
      failed += r?.failed || 0;
    }
    a.last_run = now(); a.last_result = { ok: failed === 0, failed };
    log("INFO", "lumicontrol.automations", `Automação "${a.name}" executada (demonstração)`);
    publish("automation_run", { id: a.id, name: a.name, ok: failed === 0, failed });
    pub("automations");
  })();
  return { ok: true, started: true };
});
// configurações e sistema
route("GET", "/settings", () => ({ ...clone(db.settings) }));
route("PATCH", "/settings", (b) => {
  for (const [k, v] of Object.entries(b)) if (v != null) db.settings[k] = v;
  publish("settings", db.settings); return clone(db.settings);
});
route("GET", "/network", () => {
  const d = diagnostics();
  return { interfaces: d.interfaces, selected: db.settings.network_interface || "auto",
    urls: { local: "http://localhost:8765", lan: [], lan_enabled: false },
    yeelight: { listener: { active: true, error: "", received: 12 }, last_search_at: now() - 40,
      last_search: { responses: summary().online, found: summary().online, sent: [], first_response_ms: 41 },
      interfaces: ["192.0.2.10"], rate_limit_per_minute: 55, poll_interval: 60 } };
});
route("GET", "/diagnostics", async () => { await sleep(900); return diagnostics(); });
route("GET", "/diagnostics/help", () => clone(DATA.help));
route("GET", "/logs", (b, m, q) => {
  const after = +(q.get("after") || 0);
  const order = ["DEBUG", "INFO", "WARNING", "ERROR"];
  const min = order.indexOf(q.get("level") || "DEBUG");
  return logs.filter((l) => l.seq > after && order.indexOf(l.level) >= min);
});
route("GET", "/system", () => ({
  version: DATA.version, uptime_s: Math.round(now() - db.started), urls: { local: "http://localhost:8765", lan: [], lan_enabled: false },
  bind_host: "127.0.0.1", port: 8765, lan_enabled: false, https: false, simulation: true, autostart: false,
  autostart_available: false, sessions: 0, ws_clients: 1, data_dir: "(demonstração)", update: null,
  repository: "BrunoAlmeida87/Yeelight",
}));
route("GET", "/system/backups", () => ({ database: [], updates: [] }));
route("GET", "/system/update/check", () => ({ ok: true, newer: false, current: DATA.version, latest: DATA.version }));
route("POST", "/system/.*", () => { throw new ApiError(400, "Indisponível na demonstração."); });

export async function handle(method, path, body = {}) {
  const [p, qs] = path.split("?");
  const q = new URLSearchParams(qs || "");
  for (const r of routes) {
    if (r.method !== method) continue;
    const m = p.match(r.re);
    if (!m) continue;
    const params = m.slice(1).map(decodeURIComponent);
    return clone(await r.fn(body || {}, params, q));
  }
  throw new ApiError(404, "Não disponível na demonstração.");
}

// Atividade periódica simulada: a varanda volta a responder depois de um tempo.
setTimeout(() => {
  const d = [...db.devices.values()].find((x) => x.status === "offline");
  if (!d) return;
  d.status = "online"; d.last_error = null; d.last_seen = now();
  log("INFO", "lumicontrol.yeelight", `${d.name}: reconectado (simulado)`);
  publish("device_updated", deviceDict(d), true);
}, 90_000);
