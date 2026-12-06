// Gerenciamento de dispositivos
import { post } from "../api.js";
import { deviceCard, openDeviceControl, statusOf } from "../components.js";
import { icon } from "../icons.js";
import { devicesSorted, on, roomName, store } from "../store.js";
import { $, esc, html, segmented, timeAgo, toast } from "../ui.js";
import { addManual, banners, discover, emptyDevices } from "./common.js";

export const title = "Dispositivos";

export function render(root, { setTitle, setActions }) {
  setTitle("Dispositivos", "Lâmpadas encontradas na rede local");
  const actions = html(`<div style="display:contents">
    <button class="btn" data-a="manual">${icon("plus")}<span>Adicionar por IP</span></button>
    <button class="btn primary" data-a="discover">${icon("search")}<span>Buscar</span></button></div>`);
  actions.addEventListener("click", (e) => {
    const b = e.target.closest("[data-a]"); if (!b) return;
    if (b.dataset.a === "discover") discover(b); else addManual();
  });
  setActions(actions);
  let mode = localStorage.getItem("lumi.devView") || "grid";
  const bar = html('<div style="display:flex;gap:10px;align-items:center;margin-bottom:16px;flex-wrap:wrap"></div>');
  bar.append(segmented([["grid", "Cartões"], ["list", "Lista"]], mode, (v) => { mode = v; localStorage.setItem("lumi.devView", v); renderAll(); }));
  const info = html('<span class="muted small" style="margin-left:auto"></span>');
  bar.append(info);
  const content = html("<div></div>");
  root.append(banners(), bar, content);
  const cards = new Map();

  const renderAll = () => {
    cards.clear();
    content.innerHTML = "";
    const devs = devicesSorted();
    info.textContent = `${devs.length} dispositivo(s) · busca automática a cada 5 min`;
    if (!devs.length) { content.append(emptyDevices()); return; }
    if (mode === "grid") {
      const g = html('<div class="grid"></div>');
      devs.forEach((d) => { const c = deviceCard(d); cards.set(d.id, c); g.append(c); });
      content.append(g);
      return;
    }
    const list = html('<div class="card list"></div>');
    devs.forEach((d, i) => {
      const row = html(`<div class="list-item" data-id="${esc(d.id)}">
        <span class="ico">${icon("bulb")}</span>
        <div class="grow"><div class="t"></div><div class="s"></div></div>
        <span class="st"></span>
        <button class="btn sm icon ghost" data-a="up" aria-label="Mover para cima" ${i === 0 ? "disabled" : ""}>${icon("up")}</button>
        <button class="btn sm icon ghost" data-a="down" aria-label="Mover para baixo" ${i === devs.length - 1 ? "disabled" : ""}>${icon("down")}</button>
        <button class="btn sm" data-a="open">${icon("sliders")}Controlar</button></div>`);
      row.update = () => {
        const dd = store.devices.get(d.id);
        const st = statusOf(dd);
        $(".t", row).innerHTML = `${esc(dd.name)} ${dd.simulated ? '<span class="badge sim">Simulado</span>' : ""} ${dd.manual ? '<span class="badge">Manual</span>' : ""}`;
        $(".s", row).textContent = [dd.model, `${dd.host}:${dd.port}`, roomName(dd.room_id), `visto ${timeAgo(dd.last_seen)}`].filter(Boolean).join(" · ");
        $(".st", row).innerHTML = `<span class="badge ${st.dot === "ok" ? "ok" : st.dot === "bad" ? "bad" : st.dot === "warn" ? "warn" : ""}">${esc(st.label)}</span>`;
      };
      row.update();
      cards.set(d.id, row);
      list.append(row);
    });
    list.addEventListener("click", async (e) => {
      const b = e.target.closest("[data-a]"); if (!b) return;
      const id = b.closest(".list-item").dataset.id;
      if (b.dataset.a === "open") return openDeviceControl(id);
      const ids = devicesSorted().map((x) => x.id);
      const i = ids.indexOf(id), j = b.dataset.a === "up" ? i - 1 : i + 1;
      [ids[i], ids[j]] = [ids[j], ids[i]];
      try { await post("/devices/reorder", { ids }); } catch (er) { toast(er.message, "err"); }
    });
    content.append(list);
  };
  renderAll();
  const off = on((kind, id) => {
    if (kind === "device") cards.get(id)?.update();
    else if (["devices", "rooms", "all"].includes(kind)) renderAll();
  });
  return off;
}
