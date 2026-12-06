// Estado central da interface, sincronizado via WebSocket
import { get, post } from "./api.js";

const listeners = new Set();

export const store = {
  ready: false,
  version: "",
  devices: new Map(),
  rooms: [],
  groups: [],
  scenes: [],
  automations: [],
  effects: [],
  settings: {},
  summary: { total: 0, online: 0, offline: 0, on: 0 },
  urls: { local: "", lan: [] },
  auth: {},
  simulation: false,
  update: null,
  conn: "connecting",
  pending: new Map(), // id -> nº de comandos em andamento
  errors: new Map(), // id -> {message, at}
  confirmed: new Map(), // id -> timestamp da última confirmação
};

export function on(fn) { listeners.add(fn); return () => listeners.delete(fn); }
export function emit(kind, id) { for (const fn of listeners) { try { fn(kind, id); } catch (e) { console.error(e); } } }

export async function load() {
  const b = await get("/bootstrap");
  store.version = b.version;
  store.devices = new Map(b.devices.map((d) => [d.id, d]));
  store.rooms = b.rooms;
  store.groups = b.groups;
  store.scenes = b.scenes;
  store.automations = b.automations;
  store.effects = b.effects;
  store.settings = b.settings;
  store.summary = b.summary;
  store.urls = b.urls;
  store.auth = b.auth;
  store.simulation = b.simulation;
  store.update = b.update;
  store.ready = true;
  emit("all");
}

export function devicesSorted(filter) {
  const list = [...store.devices.values()].filter(filter || (() => true));
  return list.sort((a, b) => (a.position - b.position) || a.name.localeCompare(b.name, "pt-BR"));
}

export function roomName(id) { return store.rooms.find((r) => r.id === id)?.name || ""; }

export function handleEvent(ev) {
  const d = ev.data;
  if (ev.summary) store.summary = ev.summary;
  switch (ev.type) {
    case "hello":
      if (d?.summary) store.summary = d.summary;
      emit("summary");
      break;
    case "device_state": {
      const dev = store.devices.get(d.id);
      if (!dev) return;
      dev.state = d.state;
      dev.effect = d.effect ?? dev.effect;
      emit("device", d.id);
      emit("summary");
      break;
    }
    case "device_added":
      store.devices.set(d.id, d);
      emit("devices");
      emit("summary");
      break;
    case "device_updated": {
      const prev = store.devices.get(d.id);
      store.devices.set(d.id, d);
      const structural = !prev || prev.room_id !== d.room_id || prev.favorite !== d.favorite ||
        prev.name !== d.name || prev.position !== d.position;
      emit(structural ? "devices" : "device", d.id);
      emit("summary");
      break;
    }
    case "device_removed":
      store.devices.delete(d.id);
      emit("devices");
      emit("summary");
      break;
    case "rooms": store.rooms = d; emit("rooms"); break;
    case "groups": store.groups = d; emit("groups"); break;
    case "scenes": store.scenes = d; emit("scenes"); break;
    case "automations": store.automations = d; emit("automations"); break;
    case "settings": store.settings = d; emit("settings"); break;
    case "update_available": store.update = d; emit("update"); break;
    default: emit(ev.type, d);
  }
}

/** Envia comando a um dispositivo e acompanha pendência/confirmação/erro. */
export async function command(id, cmd) {
  store.pending.set(id, (store.pending.get(id) || 0) + 1);
  emit("device", id);
  try {
    const r = await post(`/devices/${encodeURIComponent(id)}/command`, cmd);
    finish(id, r);
    return r;
  } catch (e) {
    finish(id, { ok: false, error: e.message });
    return { ok: false, error: e.message };
  }
}

export async function effect(id, eff) {
  store.pending.set(id, (store.pending.get(id) || 0) + 1);
  emit("device", id);
  try {
    const r = await post(`/devices/${encodeURIComponent(id)}/effect`, eff);
    finish(id, r);
    return r;
  } catch (e) {
    finish(id, { ok: false, error: e.message });
    return { ok: false, error: e.message };
  }
}

export function finish(id, r) {
  const n = (store.pending.get(id) || 1) - 1;
  if (n <= 0) store.pending.delete(id); else store.pending.set(id, n);
  if (r && r.ok) {
    store.errors.delete(id);
    store.confirmed.set(id, Date.now());
    if (r.state && store.devices.get(id)) store.devices.get(id).state = r.state;
  } else if (r) {
    store.errors.set(id, { message: r.error || "Falha", at: Date.now() });
  }
  emit("device", id);
}

/** Comando coletivo: marca pendência em todos os alvos. */
export async function commandTarget(target, cmd, ids) {
  ids.forEach((id) => { store.pending.set(id, (store.pending.get(id) || 0) + 1); emit("device", id); });
  try {
    const r = await post("/command", { target, command: cmd });
    const seen = new Set();
    for (const res of r.results) { finish(res.id, res); seen.add(res.id); }
    ids.filter((id) => !seen.has(id)).forEach((id) => finish(id, null));
    return r;
  } catch (e) {
    ids.forEach((id) => finish(id, { ok: false, error: e.message }));
    return { ok: false, failed: ids.length, results: [], error: e.message };
  }
}

export function targetIds(target) {
  if (target.type === "all") return [...store.devices.keys()];
  if (target.type === "room") return devicesSorted((d) => d.room_id === target.id).map((d) => d.id);
  if (target.type === "favorites") return devicesSorted((d) => d.favorite).map((d) => d.id);
  if (target.type === "group") return store.groups.find((g) => g.id === target.id)?.device_ids || [];
  return target.ids || [];
}
