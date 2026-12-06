// Tela inicial: resumo, cenas, favoritos e ambientes
import { deviceCard, transitionMs } from "../components.js";
import { icon } from "../icons.js";
import { commandTarget, devicesSorted, on, store } from "../store.js";
import { $, esc, html, reportBulk, switchEl, throttled } from "../ui.js";
import { applyScene, banners, emptyDevices, sceneSwatch } from "./common.js";

export const title = "Início";

function greeting() {
  const h = new Date().getHours();
  return h < 5 ? "Boa noite" : h < 12 ? "Bom dia" : h < 18 ? "Boa tarde" : "Boa noite";
}

export function render(root, { setTitle }) {
  setTitle(greeting(), new Date().toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" }));
  const cards = new Map();
  let roomControls = [];

  const stats = html(`<div class="stats">
    <div class="card stat lit"><span class="v tnum" data-s="on">0</span><span class="l">luzes ligadas</span></div>
    <div class="card stat"><span class="v tnum" data-s="online">0</span><span class="l">online</span></div>
    <div class="card stat"><span class="v tnum" data-s="offline">0</span><span class="l">offline</span></div>
    <div class="card stat"><div class="row"><button class="btn sm" data-all="1">${icon("sun")}Ligar</button><button class="btn sm" data-all="0">${icon("moon")}Apagar</button></div><span class="l" style="margin-top:6px">todas as luzes</span></div>
  </div>`);
  stats.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-all]"); if (!b) return;
    const { allPower } = await import("./common.js");
    allPower(b.dataset.all === "1");
  });
  const content = html("<div></div>");
  root.append(banners(), stats, content);

  const updateStats = () => {
    const s = store.summary;
    $('[data-s="on"]', stats).textContent = s.on;
    $('[data-s="online"]', stats).textContent = `${s.online}/${s.total}`;
    $('[data-s="offline"]', stats).textContent = s.offline;
  };

  const grid = (devs) => {
    const g = html('<div class="grid"></div>');
    devs.forEach((d) => {
      const c = deviceCard(d);
      if (!cards.has(d.id)) cards.set(d.id, []);
      cards.get(d.id).push(c);
      g.append(c);
    });
    return g;
  };

  const roomHeader = (titleText, iconName, target, devs) => {
    const head = html(`<div class="room-head"><span class="ico">${icon(iconName)}</span><h2>${esc(titleText)}</h2><span class="muted small">${devs.length}</span><div class="tools"></div></div>`);
    const tools = $(".tools", head);
    const ids = devs.map((d) => d.id);
    const anyOn = () => devs.some((d) => store.devices.get(d.id)?.state?.power && store.devices.get(d.id)?.status === "online");
    if (devs.some((d) => d.capabilities.includes("brightness"))) {
      const range = html('<input type="range" class="mini-slider" min="1" max="100" aria-label="Intensidade do ambiente">');
      const avg = () => {
        const on = devs.map((d) => store.devices.get(d.id)).filter((d) => d?.state?.power);
        return on.length ? Math.round(on.reduce((a, d) => a + (d.state.brightness || 0), 0) / on.length) : 50;
      };
      range.value = avg();
      const send = throttled((v) => commandTarget(target, { brightness: Number(v), transition_ms: 300 }, ids), 400);
      range.addEventListener("input", () => send(range.value));
      range.addEventListener("change", () => { send.flush(); });
      tools.append(range);
      roomControls.push(() => { if (document.activeElement !== range) range.value = avg(); });
    }
    const sw = switchEl(anyOn(), async (v) => {
      const r = await commandTarget(target, { power: v, transition_ms: transitionMs() }, ids.filter((i) => store.devices.get(i)?.status === "online"));
      reportBulk(r);
    }, `Ligar ou desligar ${titleText}`);
    tools.append(sw);
    roomControls.push(() => { $("input", sw).checked = anyOn(); });
    return head;
  };

  const renderAll = () => {
    cards.clear();
    roomControls = [];
    content.innerHTML = "";
    updateStats();
    // cenas
    if (store.scenes.length) {
      const sec = html(`<div class="section"><h2>Cenas</h2><div class="tools"><a class="btn ghost sm" href="#/scenes">Gerenciar</a></div></div>`);
      const row = html(`<div class="scenes-row">${store.scenes.map((s) => `<button class="scene-chip" data-id="${s.id}">${sceneSwatch(s)}${esc(s.name)}</button>`).join("")}</div>`);
      row.addEventListener("click", (e) => {
        const b = e.target.closest(".scene-chip"); if (!b) return;
        applyScene(store.scenes.find((s) => s.id === Number(b.dataset.id)), b);
      });
      content.append(sec, row);
    }
    if (!store.devices.size) { content.append(html('<div style="height:24px"></div>'), emptyDevices()); return; }

    const favs = devicesSorted((d) => d.favorite);
    if (favs.length) {
      content.append(html(`<div class="section"><h2>Favoritos</h2></div>`), grid(favs));
    }
    for (const room of store.rooms) {
      const devs = devicesSorted((d) => d.room_id === room.id);
      if (!devs.length) continue;
      content.append(roomHeader(room.name, room.icon, { type: "room", id: room.id }, devs), grid(devs));
    }
    const loose = devicesSorted((d) => !d.room_id || !store.rooms.some((r) => r.id === d.room_id));
    if (loose.length) {
      const titleText = store.rooms.length ? "Sem ambiente" : "Dispositivos";
      content.append(roomHeader(titleText, "bulb", { type: "devices", ids: loose.map((d) => d.id) }, loose), grid(loose));
    }
    if (!store.rooms.length && store.devices.size > 1) {
      content.append(html(`<div class="banner info" style="margin-top:20px">${icon("rooms")}<span class="grow">Organize suas lâmpadas em ambientes (Sala, Quarto…) para controlá-las juntas.</span><a class="btn sm" href="#/rooms">Criar ambientes</a></div>`));
    }
  };

  renderAll();
  const off = on((kind, id) => {
    if (kind === "device") { (cards.get(id) || []).forEach((c) => c.update()); roomControls.forEach((f) => f()); }
    else if (["devices", "rooms", "scenes", "all"].includes(kind)) renderAll();
    if (kind === "summary") updateStats();
  });
  const tick = setInterval(() => cards.forEach((cs) => cs.forEach((c) => c.update())), 5000);
  return () => { off(); clearInterval(tick); };
}
