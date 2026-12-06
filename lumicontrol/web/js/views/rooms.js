// Ambientes e grupos personalizados
import { del, patch, post, put } from "../api.js";
import { transitionMs } from "../components.js";
import { icon, ROOM_ICONS } from "../icons.js";
import { commandTarget, devicesSorted, on, store, targetIds } from "../store.js";
import { $, $$, confirmDialog, esc, html, openSheet, reportBulk, toast } from "../ui.js";

export const title = "Ambientes";

function iconPicker(selected, icons) {
  const el = html(`<div class="icon-pick">${icons.map((n) => `<button type="button" data-i="${n}" class="${n === selected ? "active" : ""}" aria-label="${n}">${icon(n)}</button>`).join("")}</div>`);
  el.value = selected;
  el.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    $$("button", el).forEach((x) => x.classList.toggle("active", x === b));
    el.value = b.dataset.i;
  });
  return el;
}

function deviceChecklist(selected, { exclusiveRoom = null } = {}) {
  const devs = devicesSorted();
  const el = html(`<div class="check-list">${devs.map((d) => {
    const other = exclusiveRoom !== null && d.room_id && d.room_id !== exclusiveRoom ? store.rooms.find((r) => r.id === d.room_id)?.name : "";
    return `<label class="check-row"><input type="checkbox" value="${esc(d.id)}" ${selected.includes(d.id) ? "checked" : ""}>
      <span>${esc(d.name)}${d.simulated ? ' <span class="badge sim">Sim</span>' : ""}</span><span class="s">${other ? `em ${esc(other)}` : esc(d.model)}</span></label>`;
  }).join("") || '<p class="muted">Nenhum dispositivo cadastrado.</p>'}</div>`);
  el.values = () => $$("input:checked", el).map((i) => i.value);
  return el;
}

export function editRoom(room) {
  const isNew = !room;
  room = room || { name: "", icon: "sofa" };
  const members = isNew ? [] : devicesSorted((d) => d.room_id === room.id).map((d) => d.id);
  const body = html(`<form><div class="field"><label>Nome</label><input class="input" maxlength="40" required placeholder="Sala, Quarto, Escritório…" value="${esc(room.name)}"></div>
    <div class="field"><label>Ícone</label></div><div class="field"><label>Dispositivos neste ambiente</label></div></form>`);
  const picker = iconPicker(room.icon, ROOM_ICONS);
  $$(".field", body)[1].append(picker);
  const list = deviceChecklist(members, { exclusiveRoom: room.id ?? -1 });
  $$(".field", body)[2].append(list, html('<span class="hint">Cada dispositivo pertence a um único ambiente. Para combinações livres, use Grupos.</span>'));
  const foot = html(`<div style="display:contents">${isNew ? "" : `<button class="btn danger" data-del style="margin-right:auto">${icon("trash")}Excluir</button>`}<button class="btn" data-c>Cancelar</button><button class="btn primary" data-ok>Salvar</button></div>`);
  const s = openSheet({ title: isNew ? "Novo ambiente" : "Editar ambiente", body, foot });
  const save = async (e) => {
    e?.preventDefault();
    const name = $("input.input", body).value.trim();
    if (!name) return;
    try {
      let id = room.id;
      if (isNew) id = (await post("/rooms", { name, icon: picker.value })).id;
      else await put(`/rooms/${id}`, { name, icon: picker.value });
      const chosen = new Set(list.values());
      const jobs = [];
      for (const d of store.devices.values()) {
        if (chosen.has(d.id) && d.room_id !== id) jobs.push(patch(`/devices/${encodeURIComponent(d.id)}`, { room_id: id }));
        if (!chosen.has(d.id) && d.room_id === id) jobs.push(patch(`/devices/${encodeURIComponent(d.id)}`, { clear_room: true }));
      }
      await Promise.all(jobs);
      toast("Ambiente salvo");
      s.close();
    } catch (er) { toast(er.message, "err"); }
  };
  body.addEventListener("submit", save);
  $("[data-ok]", foot).onclick = save;
  $("[data-c]", foot).onclick = () => s.close();
  $("[data-del]", foot)?.addEventListener("click", async () => {
    if (!await confirmDialog(`Excluir o ambiente "${room.name}"? Os dispositivos não serão removidos.`, { danger: true, ok: "Excluir" })) return;
    try { await del(`/rooms/${room.id}`); s.close(); toast("Ambiente excluído"); } catch (er) { toast(er.message, "err"); }
  });
}

function editGroup(group) {
  const isNew = !group;
  group = group || { name: "", icon: "group", device_ids: [] };
  const body = html(`<form><div class="field"><label>Nome</label><input class="input" maxlength="40" required placeholder="Ex.: Luzes do térreo" value="${esc(group.name)}"></div>
    <div class="field"><label>Ícone</label></div><div class="field"><label>Membros</label></div></form>`);
  const picker = iconPicker(group.icon, ["group", ...ROOM_ICONS, "star", "heart"]);
  $$(".field", body)[1].append(picker);
  const list = deviceChecklist(group.device_ids);
  $$(".field", body)[2].append(list);
  const foot = html(`<div style="display:contents">${isNew ? "" : `<button class="btn danger" data-del style="margin-right:auto">${icon("trash")}Excluir</button>`}<button class="btn" data-c>Cancelar</button><button class="btn primary" data-ok>Salvar</button></div>`);
  const s = openSheet({ title: isNew ? "Novo grupo" : "Editar grupo", body, foot });
  const save = async (e) => {
    e?.preventDefault();
    const payload = { name: $("input.input", body).value.trim(), icon: picker.value, device_ids: list.values() };
    if (!payload.name) return;
    try {
      if (isNew) await post("/groups", payload); else await put(`/groups/${group.id}`, payload);
      toast("Grupo salvo"); s.close();
    } catch (er) { toast(er.message, "err"); }
  };
  body.addEventListener("submit", save);
  $("[data-ok]", foot).onclick = save;
  $("[data-c]", foot).onclick = () => s.close();
  $("[data-del]", foot)?.addEventListener("click", async () => {
    if (!await confirmDialog(`Excluir o grupo "${group.name}"?`, { danger: true, ok: "Excluir" })) return;
    try { await del(`/groups/${group.id}`); s.close(); toast("Grupo excluído"); } catch (er) { toast(er.message, "err"); }
  });
}

export function render(root, { setTitle, setActions }) {
  setTitle("Ambientes e grupos", "Organize e controle várias lâmpadas de uma vez");
  const actions = html(`<div style="display:contents"><button class="btn" data-a="group">${icon("group")}<span>Novo grupo</span></button><button class="btn primary" data-a="room">${icon("plus")}<span>Novo ambiente</span></button></div>`);
  actions.addEventListener("click", (e) => {
    const a = e.target.closest("[data-a]")?.dataset.a;
    if (a === "room") editRoom(); if (a === "group") editGroup();
  });
  setActions(actions);
  const content = html("<div></div>");
  root.append(content);

  const control = async (target, power) => {
    const ids = targetIds(target).filter((id) => store.devices.get(id)?.status === "online");
    if (!ids.length) return toast("Nenhum dispositivo online neste conjunto.", "warn");
    reportBulk(await commandTarget(target, { power, transition_ms: transitionMs() }, ids), power ? "Ligado" : "Desligado");
  };

  const renderAll = () => {
    content.innerHTML = "";
    content.append(html(`<div class="section" style="margin-top:0"><h2>Ambientes</h2><span class="count">${store.rooms.length}</span></div>`));
    if (!store.rooms.length) {
      const e = html(`<div class="card empty">${icon("rooms")}<h3>Nenhum ambiente</h3><p>Crie ambientes como Sala, Quarto, Escritório, Cozinha ou Varanda.</p>
        <div class="chips" style="justify-content:center">${["Sala", "Quarto", "Escritório", "Cozinha", "Varanda"].map((n) => `<button class="btn sm" data-q="${n}">${icon("plus")}${n}</button>`).join("")}</div></div>`);
      const icons = { Sala: "sofa", Quarto: "bed", "Escritório": "desk", Cozinha: "kitchen", Varanda: "balcony" };
      e.addEventListener("click", async (ev) => {
        const b = ev.target.closest("[data-q]"); if (!b) return;
        try { await post("/rooms", { name: b.dataset.q, icon: icons[b.dataset.q] }); } catch (er) { toast(er.message, "err"); }
      });
      content.append(e);
    } else {
      const list = html('<div class="card list"></div>');
      store.rooms.forEach((r, i) => {
        const devs = devicesSorted((d) => d.room_id === r.id);
        const onN = devs.filter((d) => d.state?.power && d.status === "online").length;
        list.append(html(`<div class="list-item" data-id="${r.id}">
          <span class="ico">${icon(r.icon)}</span>
          <div class="grow"><div class="t">${esc(r.name)}</div><div class="s">${devs.length} dispositivo(s)${devs.length ? ` · ${onN} ligado(s)` : ""}</div></div>
          <button class="btn sm icon ghost" data-a="up" ${i === 0 ? "disabled" : ""} aria-label="Subir">${icon("up")}</button>
          <button class="btn sm icon ghost" data-a="down" ${i === store.rooms.length - 1 ? "disabled" : ""} aria-label="Descer">${icon("down")}</button>
          <button class="btn sm" data-a="on" ${devs.length ? "" : "disabled"}>${icon("sun")}<span>Ligar</span></button>
          <button class="btn sm" data-a="off" ${devs.length ? "" : "disabled"}>${icon("moon")}<span>Apagar</span></button>
          <button class="btn sm icon" data-a="edit" aria-label="Editar">${icon("edit")}</button></div>`));
      });
      list.addEventListener("click", async (e) => {
        const b = e.target.closest("[data-a]"); if (!b) return;
        const id = Number(b.closest(".list-item").dataset.id);
        const room = store.rooms.find((r) => r.id === id);
        const a = b.dataset.a;
        if (a === "edit") return editRoom(room);
        if (a === "on" || a === "off") return control({ type: "room", id }, a === "on");
        const ids = store.rooms.map((r) => r.id);
        const i = ids.indexOf(id), j = a === "up" ? i - 1 : i + 1;
        [ids[i], ids[j]] = [ids[j], ids[i]];
        try { await post("/rooms/reorder", { ids }); } catch (er) { toast(er.message, "err"); }
      });
      content.append(list);
    }

    content.append(html(`<div class="section"><h2>Grupos personalizados</h2><span class="count">${store.groups.length}</span></div>`));
    if (!store.groups.length) {
      content.append(html(`<div class="card empty" style="padding:28px">${icon("group")}<p>Grupos reúnem dispositivos de ambientes diferentes (ex.: “Luzes do térreo”, “Abajures”).</p></div>`));
    } else {
      const list = html('<div class="card list"></div>');
      store.groups.forEach((g) => {
        const names = g.device_ids.map((id) => store.devices.get(id)?.name).filter(Boolean);
        list.append(html(`<div class="list-item" data-id="${g.id}"><span class="ico">${icon(g.icon)}</span>
          <div class="grow"><div class="t">${esc(g.name)}</div><div class="s">${esc(names.join(", ") || "sem membros")}</div></div>
          <button class="btn sm" data-a="on">${icon("sun")}<span>Ligar</span></button>
          <button class="btn sm" data-a="off">${icon("moon")}<span>Apagar</span></button>
          <button class="btn sm icon" data-a="edit" aria-label="Editar">${icon("edit")}</button></div>`));
      });
      list.addEventListener("click", (e) => {
        const b = e.target.closest("[data-a]"); if (!b) return;
        const id = Number(b.closest(".list-item").dataset.id);
        if (b.dataset.a === "edit") return editGroup(store.groups.find((g) => g.id === id));
        control({ type: "group", id }, b.dataset.a === "on");
      });
      content.append(list);
    }
  };
  renderAll();
  let t;
  return on((kind) => {
    if (["rooms", "groups", "devices", "all", "device"].includes(kind)) { clearTimeout(t); t = setTimeout(renderAll, kind === "device" ? 400 : 0); }
  });
}
