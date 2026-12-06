// Automações: horários, temporizadores e sequências
import { del, post, put } from "../api.js";
import { icon } from "../icons.js";
import { on, store } from "../store.js";
import { $, $$, confirmDialog, DAY_NAMES, describeDays, durationLabel, esc, fmtDateTime, html, openSheet, segmented, switchEl, timeAgo, toast } from "../ui.js";
import { describeState, stateEditor, targetLabel, targetPicker } from "./editors.js";

export const title = "Automações";

function describeAction(a) {
  const tgt = a.target ? ` — ${targetLabel(a.target)}` : "";
  switch (a.type) {
    case "power": return `${a.on ? "Ligar" : "Desligar"}${tgt}`;
    case "state": return `${describeState(a.state)}${tgt}`;
    case "scene": return `Cena “${store.scenes.find((s) => s.id === a.scene_id)?.name || "removida"}”`;
    case "effect": return `${store.effects.find((e) => e.id === a.effect)?.name || a.effect}${a.duration_s ? ` (${durationLabel(a.duration_s)})` : ""}${tgt}`;
    case "ramp": return `Intensidade → ${a.brightness}% em ${durationLabel(a.duration_s)}${tgt}`;
    case "delay": return `Aguardar ${durationLabel(a.seconds)}`;
    default: return a.type;
  }
}

const TEMPLATES = [
  { icon: "sunrise", name: "Despertar com nascer do sol", data: { name: "Despertar", trigger: { type: "time", time: "06:30", days: [0, 1, 2, 3, 4] }, actions: [{ type: "effect", target: { type: "all" }, effect: "sunrise", duration_s: 900, brightness: 100 }] } },
  { icon: "sunset", name: "Pôr do sol antes de dormir", data: { name: "Hora de dormir", trigger: { type: "time", time: "22:30", days: [0, 1, 2, 3, 4, 5, 6] }, actions: [{ type: "effect", target: { type: "all" }, effect: "sunset", duration_s: 1800 }] } },
  { icon: "moon", name: "Apagar tudo à meia-noite", data: { name: "Apagar tudo", trigger: { type: "time", time: "00:00", days: [0, 1, 2, 3, 4, 5, 6] }, actions: [{ type: "power", target: { type: "all" }, on: false, transition_ms: 3000 }] } },
  { icon: "timer", name: "Temporizador: desligar em 30 min", timer: 30, data: { name: "Temporizador", actions: [{ type: "effect", target: { type: "all" }, effect: "fade_off", duration_s: 300 }] } },
  { icon: "home", name: "Boas-vindas ao entardecer", data: { name: "Boas-vindas", trigger: { type: "time", time: "18:30", days: [0, 1, 2, 3, 4] }, actions: [{ type: "state", target: { type: "all" }, state: { power: true, brightness: 80, color_temp: 2700, transition_ms: 5000 } }] } },
];

function actionEditor(a, index, onRemove) {
  const kind = ["power", "state", "effect"].includes(a.type) ? "light" : a.type;
  const box = html(`<div class="action-box"><div class="ah"><span class="n">${index + 1}</span><select class="input" style="min-height:34px;width:auto">
    <option value="light">Iluminação</option><option value="scene">Ativar cena</option><option value="ramp">Alterar intensidade gradualmente</option><option value="delay">Aguardar</option></select>
    <span class="grow"></span><button type="button" class="btn sm icon ghost" aria-label="Remover ação">${icon("trash")}</button></div><div class="ab"></div></div>`);
  const sel = $("select", box), ab = $(".ab", box);
  sel.value = kind;
  $(".ah button", box).onclick = onRemove;
  let get = () => null;
  const build = () => {
    ab.innerHTML = "";
    const k = sel.value;
    if (k === "light") {
      const entry = a.type === "effect" ? { effect: a.effect, duration_s: a.duration_s, brightness: a.brightness }
        : a.type === "power" ? (a.on ? { power: true } : { power: false }) : (a.state || { power: true, brightness: 80, color_temp: 3000 });
      const tp = targetPicker(a.target || { type: "all" });
      const se = stateEditor(entry);
      const tr = html(`<div class="field"><label>Transição (segundos)</label><input class="input" type="number" min="0" max="600" step="0.5" value="${((a.transition_ms ?? a.state?.transition_ms ?? 1000) / 1000)}"></div>`);
      const f = html('<div class="field"><label>Dispositivos</label></div>');
      f.append(tp);
      ab.append(f, se, tr);
      get = () => {
        const v = se.value();
        const target = tp.value();
        const t = Math.round(Number($("input", tr).value || 0) * 1000);
        if (v.effect) return { type: "effect", target, effect: v.effect, duration_s: v.duration_s ?? null, brightness: v.brightness };
        if (v.power === false) return { type: "power", target, on: false, transition_ms: t };
        return { type: "state", target, state: { ...v, transition_ms: t } };
      };
    } else if (k === "scene") {
      ab.append(html(`<div class="field"><label>Cena</label><select class="input">${store.scenes.map((s) => `<option value="${s.id}" ${s.id === a.scene_id ? "selected" : ""}>${esc(s.name)}</option>`).join("")}</select></div>`));
      get = () => ({ type: "scene", scene_id: Number($("select", ab).value) });
    } else if (k === "ramp") {
      const tp = targetPicker(a.target || { type: "all" });
      const f = html('<div class="field"><label>Dispositivos</label></div>');
      f.append(tp);
      ab.append(f, html(`<div class="row-fields"><div class="field"><label>Intensidade final (%)</label><input class="input" data-k="b" type="number" min="1" max="100" value="${a.brightness || 100}"></div>
        <div class="field"><label>Duração (minutos)</label><input class="input" data-k="d" type="number" min="1" max="240" value="${Math.round((a.duration_s || 1800) / 60)}"></div></div>`));
      get = () => ({ type: "ramp", target: tp.value(), brightness: Number($('[data-k="b"]', ab).value), duration_s: Number($('[data-k="d"]', ab).value) * 60 });
    } else {
      ab.append(html(`<div class="field"><label>Aguardar (minutos)</label><input class="input" type="number" min="0.1" step="0.5" max="360" value="${(a.seconds || 300) / 60}"></div>`));
      get = () => ({ type: "delay", seconds: Math.max(1, Math.round(Number($("input", ab).value) * 60)) });
    }
  };
  sel.addEventListener("change", () => { a = { type: sel.value === "light" ? "state" : sel.value }; build(); });
  build();
  box.value = () => get();
  return box;
}

function toLocalInput(at) {
  if (!/[zZ]|[+-]\d\d:\d\d$/.test(at)) return at.slice(0, 16);
  const d = new Date(at);
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function editAutomation(auto, { timerMinutes = null } = {}) {
  const isNew = !auto?.id;
  auto = structuredClone(auto || { name: "", enabled: true, trigger: { type: "time", time: "07:00", days: [0, 1, 2, 3, 4] }, actions: [{ type: "state", target: { type: "all" }, state: { power: true, brightness: 80, color_temp: 3000 } }] });
  if (timerMinutes) auto.trigger = { type: "timer", minutes: timerMinutes };
  let ttype = auto.trigger.type === "once" ? "once" : auto.trigger.type;
  const days = new Set(auto.trigger.days || [0, 1, 2, 3, 4, 5, 6]);
  const onceVal = auto.trigger.at ? toLocalInput(auto.trigger.at) : "";
  const body = html(`<form>
    <div class="field"><label>Nome</label><input class="input" data-k="name" maxlength="80" required value="${esc(auto.name)}" placeholder="Ex.: Despertar"></div>
    <div class="field"><label>Quando</label><div data-seg></div></div>
    <div data-t="time"><div class="row-fields"><div class="field"><label>Horário</label><input class="input" type="time" data-k="time" value="${esc(auto.trigger.time || "07:00")}" required></div></div>
      <div class="field"><label>Dias da semana</label><div class="days">${DAY_NAMES.map((n, i) => `<button type="button" data-d="${i}" class="${days.has(i) ? "active" : ""}">${n}</button>`).join("")}</div></div></div>
    <div data-t="once" class="hidden"><div class="field"><label>Data e hora</label><input class="input" type="datetime-local" data-k="at" value="${esc(onceVal)}"></div></div>
    <div data-t="timer" class="hidden"><div class="field"><label>Executar daqui a (minutos)</label><input class="input" type="number" min="1" max="1440" data-k="minutes" value="${auto.trigger.minutes || 30}"></div></div>
    <p class="hint">Fuso horário: ${esc(store.settings.timezone || "America/Sao_Paulo")}. As automações só são executadas enquanto o servidor LumiControl estiver em execução.</p>
    <div class="section" style="margin:16px 0 10px"><h2 style="font-size:16px">Ações (executadas em sequência)</h2></div>
    <div data-actions></div>
    <button type="button" class="btn sm" data-add>${icon("plus")}Adicionar ação</button></form>`);
  const seg = segmented([["time", "Horário"], ["once", "Data específica"], ["timer", "Temporizador"]], ttype, (v) => { ttype = v; syncT(); });
  $("[data-seg]", body).append(seg);
  const syncT = () => $$("[data-t]", body).forEach((x) => x.classList.toggle("hidden", x.dataset.t !== ttype));
  syncT();
  $(".days", body).addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    const d = Number(b.dataset.d);
    if (days.has(d)) days.delete(d); else days.add(d);
    b.classList.toggle("active", days.has(d));
  });
  const list = $("[data-actions]", body);
  let editors = [];
  const renderActions = (actions) => {
    list.innerHTML = "";
    editors = actions.map((a, i) => actionEditor(a, i, () => { const cur = editors.map((e) => e.value()); cur.splice(i, 1); renderActions(cur); }));
    editors.forEach((e) => list.append(e));
  };
  renderActions(auto.actions);
  $("[data-add]", body).onclick = () => renderActions([...editors.map((e) => e.value()), { type: "delay", seconds: 300 }]);

  const foot = html(`<div style="display:contents">${isNew ? "" : `<button class="btn danger" data-del style="margin-right:auto">${icon("trash")}</button>`}<button class="btn" data-c>Cancelar</button><button class="btn primary" data-ok>Salvar</button></div>`);
  const s = openSheet({ title: isNew ? "Nova automação" : "Editar automação", body, foot, wide: true });
  const save = async (e) => {
    e?.preventDefault();
    let trigger;
    if (ttype === "time") {
      if (!days.size) { toast("Escolha ao menos um dia", "warn"); return; }
      trigger = { type: "time", time: $('[data-k="time"]', body).value, days: [...days].sort() };
    } else if (ttype === "once") {
      const at = $('[data-k="at"]', body).value;
      if (!at) { toast("Informe data e hora", "warn"); return; }
      trigger = { type: "once", at: at.length === 16 ? at + ":00" : at };
    } else {
      const m = Number($('[data-k="minutes"]', body).value || 0);
      trigger = { type: "once", at: new Date(Date.now() + m * 60000).toISOString() };
    }
    const payload = { name: $('[data-k="name"]', body).value.trim() || "Automação", enabled: true, trigger, actions: editors.map((x) => x.value()) };
    if (!payload.actions.length) { toast("Adicione ao menos uma ação", "warn"); return; }
    try {
      if (isNew) await post("/automations", payload); else await put(`/automations/${auto.id}`, payload);
      toast(ttype === "timer" ? "Temporizador iniciado" : "Automação salva"); s.close();
    } catch (er) { toast(er.message, "err", 6000); }
  };
  body.addEventListener("submit", save);
  $("[data-ok]", foot).onclick = save;
  $("[data-c]", foot).onclick = () => s.close();
  $("[data-del]", foot)?.addEventListener("click", async () => {
    if (!await confirmDialog(`Excluir "${auto.name}"?`, { danger: true, ok: "Excluir" })) return;
    try { await del(`/automations/${auto.id}`); s.close(); toast("Automação excluída"); } catch (er) { toast(er.message, "err"); }
  });
}

function pauseMenu(a) {
  const body = html(`<div class="list">${[[1, "Por 1 hora"], [8, "Por 8 horas"], [24, "Por 1 dia"], [24 * 7, "Por 1 semana"]].map(([h, l]) => `<button class="list-item btn ghost" style="justify-content:flex-start;border-radius:0" data-h="${h}">${icon("pause")}${l}</button>`).join("")}</div>`);
  const s = openSheet({ title: `Pausar “${a.name}”`, body });
  body.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-h]"); if (!b) return;
    try { await post(`/automations/${a.id}/pause`, { hours: Number(b.dataset.h) }); toast("Automação pausada"); s.close(); } catch (er) { toast(er.message, "err"); }
  });
}

export function render(root, { setTitle, setActions }) {
  setTitle("Automações", "Horários, temporizadores e rotinas de luz");
  const actions = html(`<div style="display:contents"><button class="btn" data-a="timer">${icon("timer")}<span>Temporizador</span></button><button class="btn primary" data-a="new">${icon("plus")}<span>Nova automação</span></button></div>`);
  actions.addEventListener("click", (e) => {
    const a = e.target.closest("[data-a]")?.dataset.a;
    if (a === "new") editAutomation();
    if (a === "timer") editAutomation({ name: "Temporizador", actions: [{ type: "power", target: { type: "all" }, on: false, transition_ms: 3000 }], trigger: { type: "timer" } }, { timerMinutes: 30 });
  });
  setActions(actions);
  const content = html("<div></div>");
  root.append(html(`<div class="banner info">${icon("info")}<span class="grow">As automações ficam salvas neste computador e funcionam enquanto o servidor LumiControl estiver em execução (recomenda-se ativar “Iniciar com o Windows”).</span></div>`), content);

  const renderAll = () => {
    content.innerHTML = "";
    const autos = [...store.automations].sort((a, b) => (a.next_run || 9e12) - (b.next_run || 9e12));
    if (autos.length) {
      const list = html('<div style="display:flex;flex-direction:column;gap:10px"></div>');
      autos.forEach((a) => {
        const paused = a.paused_until && a.paused_until * 1000 > Date.now();
        const when = a.trigger.type === "time" ? a.trigger.time : new Date(a.trigger.at).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
        const sub = a.trigger.type === "time" ? describeDays(a.trigger.days) : `Uma vez · ${new Date(a.trigger.at).toLocaleDateString("pt-BR")}`;
        const last = a.last_run ? ` · última execução ${timeAgo(a.last_run)}${a.last_result && !a.last_result.ok ? " (com falhas)" : ""}` : "";
        const state = !a.enabled ? "Desativada" : paused ? `Pausada até ${fmtDateTime(a.paused_until)}` : a.next_run ? `Próxima: ${fmtDateTime(a.next_run)}` : "Sem próxima execução";
        const card = html(`<div class="card auto-card ${a.enabled && !paused ? "" : "disabled"}" data-id="${a.id}">
          <div class="when tnum">${esc(when)}</div>
          <div class="grow"><div class="t">${esc(a.name)} ${a.running ? '<span class="badge warn">Executando</span>' : ""}</div>
            <div class="s">${esc(sub)} · ${esc(a.actions.map(describeAction).join(" → "))}</div>
            <div class="s">${esc(state)}${esc(last)}</div></div>
          <div class="chips"><button class="btn sm icon" data-a="run" title="Executar agora" aria-label="Executar agora">${icon("play")}</button>
          <button class="btn sm icon" data-a="${paused ? "resume" : "pause"}" title="${paused ? "Retomar" : "Pausar temporariamente"}" aria-label="Pausar">${icon(paused ? "refresh" : "pause")}</button>
          <button class="btn sm icon" data-a="edit" aria-label="Editar">${icon("edit")}</button></div></div>`);
        const sw = switchEl(a.enabled, async (v) => {
          try { await post(`/automations/${a.id}/enabled`, { enabled: v }); } catch (er) { toast(er.message, "err"); }
        }, "Ativar automação");
        card.append(sw);
        list.append(card);
      });
      list.addEventListener("click", async (e) => {
        const b = e.target.closest("[data-a]"); if (!b) return;
        const a = store.automations.find((x) => x.id === Number(b.closest(".auto-card").dataset.id));
        const act = b.dataset.a;
        try {
          if (act === "edit") return editAutomation(a);
          if (act === "pause") return pauseMenu(a);
          if (act === "resume") { await post(`/automations/${a.id}/pause`, { hours: null }); toast("Automação retomada"); }
          if (act === "run") { await post(`/automations/${a.id}/run`); toast(`Executando “${a.name}”`); }
        } catch (er) { toast(er.message, "err"); }
      });
      content.append(list);
    } else {
      content.append(html(`<div class="card empty" style="padding:30px">${icon("clock")}<h3>Nenhuma automação</h3><p>Comece com um modelo:</p></div>`));
    }
    content.append(html('<div class="section"><h2>Modelos prontos</h2></div>'));
    const tpl = html(`<div class="templates">${TEMPLATES.map((t, i) => `<button class="template" data-i="${i}">${icon(t.icon)}<span>${esc(t.name)}</span></button>`).join("")}</div>`);
    tpl.addEventListener("click", (e) => {
      const b = e.target.closest("[data-i]"); if (!b) return;
      const t = TEMPLATES[Number(b.dataset.i)];
      editAutomation(structuredClone(t.data), { timerMinutes: t.timer || null });
    });
    content.append(tpl);
  };
  renderAll();
  const tick = setInterval(renderAll, 30000);
  const off = on((kind) => {
    if (["automations", "scenes", "rooms", "groups", "all"].includes(kind)) renderAll();
  });
  return () => { off(); clearInterval(tick); };
}
