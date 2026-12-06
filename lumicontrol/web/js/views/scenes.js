// Cenas de iluminação
import { del, post, put } from "../api.js";
import { icon, SCENE_ICONS } from "../icons.js";
import { devicesSorted, on, store } from "../store.js";
import { $, $$, confirmDialog, esc, html, openSheet, segmented, toast } from "../ui.js";
import { applyScene, sceneSwatch } from "./common.js";
import { describeState, stateEditor, targetLabel, targetPicker } from "./editors.js";

export const title = "Cenas";

const COLORS = ["#ffb547", "#ff7a59", "#ff2fb3", "#8b5cf6", "#4b3bd6", "#3a86ff", "#2ec4b6", "#3ddc97", "#ffd166", "#d8ecff", "#5a5f8c", "#ff6a00"];

function describeScene(s) {
  const n = Object.keys(s.device_states || {}).length;
  if (n) return `${n} dispositivo(s) com estados individuais`;
  return `${describeState(s.default_state)} · ${targetLabel(s.target)}`;
}

export function editScene(scene) {
  const isNew = !scene;
  scene = scene ? structuredClone(scene) : { name: "", icon: "star", color: "#ffb547", target: { type: "all" }, default_state: { power: true, brightness: 70, color_temp: 3000 }, device_states: {}, transition_ms: 800 };
  let mode = Object.keys(scene.device_states || {}).length ? "each" : "same";
  const body = html(`<form>
    <div class="row-fields"><div class="field"><label>Nome</label><input class="input" data-k="name" maxlength="40" required value="${esc(scene.name)}"></div>
    <div class="field"><label>Transição (segundos)</label><input class="input" type="number" step="0.1" min="0" max="600" data-k="tr" value="${(scene.transition_ms ?? 800) / 1000}"></div></div>
    <div class="field"><label>Ícone</label><div class="icon-pick">${SCENE_ICONS.map((n) => `<button type="button" data-i="${n}" class="${n === scene.icon ? "active" : ""}">${icon(n)}</button>`).join("")}</div></div>
    <div class="field"><label>Cor do cartão</label><div class="palette" style="justify-content:flex-start">${COLORS.map((c) => `<button type="button" class="swatch" data-c="${c}" style="background:${c};${c === scene.color ? "outline:3px solid var(--text);outline-offset:2px" : ""}"></button>`).join("")}</div></div>
    <div class="field"><label>Configuração</label><div data-seg></div></div>
    <div data-same></div><div data-each class="hidden"></div></form>`);
  const seg = segmented([["same", "Mesmo estado para todos"], ["each", "Estado por dispositivo"]], mode, (v) => { mode = v; sync(); });
  $("[data-seg]", body).append(seg);
  // ícone / cor
  $(".icon-pick", body).addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    $$(".icon-pick button", body).forEach((x) => x.classList.toggle("active", x === b)); scene.icon = b.dataset.i;
  });
  $(".palette", body).addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    $$(".palette .swatch", body).forEach((x) => (x.style.outline = x === b ? "3px solid var(--text)" : ""));
    scene.color = b.dataset.c;
  });
  // modo "mesmo estado"
  const same = $("[data-same]", body);
  const tp = targetPicker(scene.target?.type === "devices" && mode === "each" ? { type: "all" } : scene.target);
  const se = stateEditor(scene.default_state || { power: true, brightness: 70, color_temp: 3000 });
  same.append(html('<div class="field"><label>Aplicar em</label></div>'), se);
  $(".field", same).append(tp);
  // modo "por dispositivo"
  const each = $("[data-each]", body);
  const editors = new Map();
  devicesSorted().forEach((d) => {
    const st = scene.device_states?.[d.id];
    const box = html(`<div class="action-box"><div class="ah"><input type="checkbox" ${st ? "checked" : ""} style="width:18px;height:18px;accent-color:var(--accent)"><span class="grow">${esc(d.name)}</span><span class="muted small">${esc(d.model)}</span></div></div>`);
    const ed = stateEditor(st || { power: true, brightness: d.state?.brightness || 70, color_temp: d.state?.color_temp || 3000 });
    const chk = $("input", box);
    const syncBox = () => ed.classList.toggle("hidden", !chk.checked);
    chk.addEventListener("change", syncBox);
    box.append(ed); syncBox();
    editors.set(d.id, { chk, ed });
    each.append(box);
  });
  if (!editors.size) each.append(html('<p class="muted">Nenhum dispositivo cadastrado.</p>'));
  const sync = () => { same.classList.toggle("hidden", mode !== "same"); each.classList.toggle("hidden", mode !== "each"); };
  sync();

  const foot = html(`<div style="display:contents">${isNew ? "" : `<button class="btn danger" data-del style="margin-right:auto">${icon("trash")}</button>`}<button class="btn" data-c>Cancelar</button><button class="btn primary" data-ok>Salvar cena</button></div>`);
  const s = openSheet({ title: isNew ? "Nova cena" : "Editar cena", body, foot, wide: true });
  const save = async (e) => {
    e?.preventDefault();
    const payload = {
      name: $('[data-k="name"]', body).value.trim(), icon: scene.icon, color: scene.color,
      transition_ms: Math.round(Number($('[data-k="tr"]', body).value || 0) * 1000),
    };
    if (!payload.name) { toast("Informe um nome", "warn"); return; }
    if (mode === "same") {
      payload.target = tp.value(); payload.default_state = se.value(); payload.device_states = {};
      if (payload.target.type === "devices" && !payload.target.ids.length) { toast("Selecione ao menos um dispositivo", "warn"); return; }
    } else {
      payload.device_states = {};
      editors.forEach(({ chk, ed }, id) => { if (chk.checked) payload.device_states[id] = ed.value(); });
      if (!Object.keys(payload.device_states).length) { toast("Selecione ao menos um dispositivo", "warn"); return; }
      payload.target = { type: "devices", ids: Object.keys(payload.device_states) };
      payload.default_state = null;
    }
    try {
      if (isNew) await post("/scenes", payload); else await put(`/scenes/${scene.id}`, payload);
      toast("Cena salva"); s.close();
    } catch (er) { toast(er.message, "err", 5000); }
  };
  body.addEventListener("submit", save);
  $("[data-ok]", foot).onclick = save;
  $("[data-c]", foot).onclick = () => s.close();
  $("[data-del]", foot)?.addEventListener("click", async () => {
    if (!await confirmDialog(`Excluir a cena "${scene.name}"?`, { danger: true, ok: "Excluir" })) return;
    try { await del(`/scenes/${scene.id}`); s.close(); toast("Cena excluída"); } catch (er) { toast(er.message, "err"); }
  });
}

function captureScene() {
  const body = html(`<form><p class="hint" style="margin-top:0">Grava a cor, a intensidade, a temperatura e o estado (ligado/desligado) atuais de cada dispositivo.</p>
    <div class="field"><label>Nome da cena</label><input class="input" maxlength="40" required placeholder="Ex.: Jantar"></div>
    <div class="field"><label>Dispositivos</label></div>
    <div class="field"><label>Substituir uma cena existente (opcional)</label><select class="input" data-k="over"><option value="">Criar nova cena</option>${store.scenes.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("")}</select></div></form>`);
  const tp = targetPicker({ type: "all" });
  $$(".field", body)[1].append(tp);
  const foot = html(`<div style="display:contents"><button class="btn" data-c>Cancelar</button><button class="btn primary" data-ok>Salvar estado atual</button></div>`);
  const s = openSheet({ title: "Salvar estado atual como cena", body, foot });
  const save = async (e) => {
    e?.preventDefault();
    const over = $('[data-k="over"]', body).value;
    const name = $("input", body).value.trim() || (over ? store.scenes.find((x) => x.id === Number(over))?.name : "");
    if (!name) { toast("Informe um nome", "warn"); return; }
    try {
      const r = await post("/scenes/capture", { name, target: tp.value(), scene_id: over ? Number(over) : null });
      toast(`Cena salva com ${r.devices} dispositivo(s)`); s.close();
    } catch (er) { toast(er.message, "err"); }
  };
  body.addEventListener("submit", save);
  $("[data-ok]", foot).onclick = save;
  $("[data-c]", foot).onclick = () => s.close();
}

export function render(root, { setTitle, setActions }) {
  setTitle("Cenas", "Combinações de luz para cada momento");
  const actions = html(`<div style="display:contents"><button class="btn" data-a="capture">${icon("download")}<span>Salvar estado atual</span></button><button class="btn primary" data-a="new">${icon("plus")}<span>Nova cena</span></button></div>`);
  actions.addEventListener("click", (e) => {
    const a = e.target.closest("[data-a]")?.dataset.a;
    if (a === "new") editScene(); if (a === "capture") captureScene();
  });
  setActions(actions);
  const content = html("<div></div>");
  root.append(content);
  const renderAll = () => {
    content.innerHTML = "";
    if (!store.scenes.length) {
      content.append(html(`<div class="card empty">${icon("scene")}<h3>Nenhuma cena</h3><p>Crie uma cena ou salve o estado atual das luzes.</p></div>`));
      return;
    }
    const grid = html('<div class="scene-grid"></div>');
    store.scenes.forEach((s) => {
      grid.append(html(`<div class="card scene-card" data-id="${s.id}">
        <div style="display:flex;gap:12px;align-items:center">${sceneSwatch(s)}<div style="min-width:0"><div class="nm">${esc(s.name)}</div><div class="ds">${esc(describeScene(s))}</div></div></div>
        <div class="row"><button class="btn primary sm" data-a="apply">${icon("play")}Ativar</button>
        <button class="btn sm icon" data-a="edit" aria-label="Editar">${icon("edit")}</button>
        <button class="btn sm icon" data-a="dup" aria-label="Duplicar">${icon("copy")}</button>
        <button class="btn sm icon" data-a="del" aria-label="Excluir">${icon("trash")}</button></div></div>`));
    });
    grid.addEventListener("click", async (e) => {
      const b = e.target.closest("[data-a]"); if (!b) return;
      const card = b.closest(".scene-card");
      const scene = store.scenes.find((s) => s.id === Number(card.dataset.id));
      const a = b.dataset.a;
      if (a === "apply") return applyScene(scene, card);
      if (a === "edit") return editScene(scene);
      if (a === "dup") { try { await post(`/scenes/${scene.id}/duplicate`); toast("Cena duplicada"); } catch (er) { toast(er.message, "err"); } return; }
      if (a === "del") {
        if (!await confirmDialog(`Excluir a cena "${scene.name}"?`, { danger: true, ok: "Excluir" })) return;
        try { await del(`/scenes/${scene.id}`); toast("Cena excluída"); } catch (er) { toast(er.message, "err"); }
      }
    });
    content.append(grid);
  };
  renderAll();
  return on((kind) => { if (["scenes", "all", "rooms", "groups"].includes(kind)) renderAll(); });
}
