// Componentes e utilidades de interface
import { icon } from "./icons.js";

export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/** Cria elemento a partir de HTML (o chamador é responsável por escapar dados). */
export function html(str) {
  const t = document.createElement("template");
  t.innerHTML = str.trim();
  return t.content.firstElementChild;
}

export function $(sel, root = document) { return root.querySelector(sel); }
export function $$(sel, root = document) { return [...root.querySelectorAll(sel)]; }

// ------------------------------------------------------------------ toasts
export function toast(message, kind = "ok", ms = 3200) {
  let box = $(".toasts");
  if (!box) { box = html('<div class="toasts" role="status" aria-live="polite"></div>'); document.body.append(box); }
  const ic = { ok: "checkCircle", err: "x", warn: "alert", info: "info" }[kind] || "info";
  const t = html(`<div class="toast ${kind}">${icon(ic)}<span>${esc(message)}</span></div>`);
  box.append(t);
  setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 300); }, ms);
}

/** Resume o resultado de um comando coletivo. */
export function reportBulk(r, okMsg) {
  if (!r) return;
  if (r.error && !r.results?.length) return toast(r.error, "err", 5000);
  if (r.failed) {
    const names = (r.results || []).filter((x) => !x.ok).map((x) => x.name || x.id.split(":").pop());
    toast(`${r.succeeded} ok, ${r.failed} falharam${names.length ? "" : ""}. Veja os cartões marcados em vermelho.`, "warn", 5000);
  } else if (okMsg) toast(okMsg, "ok");
}

// ------------------------------------------------------------------ sheet / modal
let sheetStack = [];

export function openSheet({ title, body, foot, wide = false, onClose, headExtra = "" }) {
  const overlay = html('<div class="overlay"></div>');
  const sheet = html(`<div class="sheet ${wide ? "wide" : ""}" role="dialog" aria-modal="true">
    <div class="grabber"></div>
    <div class="sh-head"><h2>${esc(title)}</h2>${headExtra}<button class="btn ghost icon" data-close aria-label="Fechar">${icon("close")}</button></div>
    <div class="sh-body"></div>
  </div>`);
  const bodyEl = $(".sh-body", sheet);
  if (typeof body === "string") bodyEl.innerHTML = body; else if (body) bodyEl.append(body);
  if (foot) {
    const f = html('<div class="sh-foot"></div>');
    if (typeof foot === "string") f.innerHTML = foot; else f.append(foot);
    sheet.append(f);
  }
  document.body.append(overlay, sheet);
  document.body.style.overflow = "hidden";
  requestAnimationFrame(() => { overlay.classList.add("open"); sheet.classList.add("open"); });
  const api = {
    el: sheet, body: bodyEl,
    close() {
      if (api.closed) return;
      api.closed = true;
      overlay.classList.remove("open"); sheet.classList.remove("open");
      setTimeout(() => { overlay.remove(); sheet.remove(); }, 240);
      sheetStack = sheetStack.filter((s) => s !== api);
      if (!sheetStack.length) document.body.style.overflow = "";
      onClose && onClose();
    },
  };
  overlay.addEventListener("click", api.close);
  $("[data-close]", sheet).addEventListener("click", api.close);
  // arrastar para baixo fecha (mobile)
  let startY = null;
  $(".grabber", sheet).addEventListener("pointerdown", (e) => { startY = e.clientY; });
  sheet.addEventListener("pointerup", (e) => { if (startY != null && e.clientY - startY > 80) api.close(); startY = null; });
  sheetStack.push(api);
  return api;
}

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && sheetStack.length) sheetStack[sheetStack.length - 1].close();
});

export function confirmDialog(message, { title = "Confirmar", ok = "Confirmar", danger = false } = {}) {
  return new Promise((resolve) => {
    let result = false;
    const foot = html(`<div style="display:contents"><button class="btn" data-no>Cancelar</button><button class="btn ${danger ? "danger" : "primary"}" data-yes>${esc(ok)}</button></div>`);
    const s = openSheet({ title, body: `<p>${esc(message)}</p>`, foot, onClose: () => resolve(result) });
    $("[data-no]", foot).onclick = () => s.close();
    $("[data-yes]", foot).onclick = () => { result = true; s.close(); };
  });
}

export function promptDialog(title, { label = "", value = "", placeholder = "", ok = "Salvar" } = {}) {
  return new Promise((resolve) => {
    let result = null;
    const body = html(`<form><div class="field"><label>${esc(label)}</label><input class="input" maxlength="60" value="${esc(value)}" placeholder="${esc(placeholder)}" required></div></form>`);
    const foot = html(`<div style="display:contents"><button class="btn" data-no>Cancelar</button><button class="btn primary" data-yes>${esc(ok)}</button></div>`);
    const s = openSheet({ title, body, foot, onClose: () => resolve(result) });
    const input = $("input", body);
    setTimeout(() => input.focus(), 120);
    const submit = (e) => { e?.preventDefault(); if (!input.value.trim()) return; result = input.value.trim(); s.close(); };
    body.addEventListener("submit", submit);
    $("[data-yes]", foot).onclick = submit;
    $("[data-no]", foot).onclick = () => s.close();
  });
}

// ------------------------------------------------------------------ slider
/**
 * Slider horizontal acessível (mouse, toque e teclado).
 * onInput: durante o arraste; onChange: ao soltar.
 */
export function slider({ min = 1, max = 100, value = 50, step = 1, cls = "", format = (v) => v, iconName = "", onInput, onChange }) {
  const el = html(`<div class="slider ${cls}" role="slider" tabindex="0" aria-valuemin="${min}" aria-valuemax="${max}">
    <div class="fill"></div><div class="thumb"></div><div class="val"><span class="v tnum"></span>${iconName ? icon(iconName) : ""}</div></div>`);
  const fill = $(".fill", el), thumb = $(".thumb", el), label = $(".v", el);
  let cur = value;
  const isCt = cls.includes("ct");
  if (isCt) fill.style.display = "none";
  const render = () => {
    const pct = ((cur - min) / (max - min || 1)) * 100;
    fill.style.width = pct + "%";
    thumb.style.left = `calc(${Math.min(97, Math.max(3, pct))}%)`;
    label.textContent = format(cur);
    el.setAttribute("aria-valuenow", cur);
    el.setAttribute("aria-valuetext", format(cur));
  };
  const fromX = (x) => {
    const r = el.getBoundingClientRect();
    const v = min + ((x - r.left) / r.width) * (max - min);
    return Math.min(max, Math.max(min, Math.round(v / step) * step));
  };
  el.dragging = false;
  el.addEventListener("pointerdown", (e) => {
    el.setPointerCapture(e.pointerId);
    el.dragging = true;
    cur = fromX(e.clientX); render(); onInput && onInput(cur);
  });
  el.addEventListener("pointermove", (e) => {
    if (!el.dragging) return;
    const v = fromX(e.clientX);
    if (v !== cur) { cur = v; render(); onInput && onInput(cur); }
  });
  const end = () => { if (!el.dragging) return; el.dragging = false; el.lastDrag = Date.now(); onChange && onChange(cur); };
  el.addEventListener("pointerup", end);
  el.addEventListener("pointercancel", end);
  el.addEventListener("keydown", (e) => {
    const big = (max - min) / 10;
    const delta = { ArrowRight: step, ArrowUp: step, ArrowLeft: -step, ArrowDown: -step, PageUp: big, PageDown: -big }[e.key];
    if (delta === undefined) return;
    e.preventDefault();
    cur = Math.min(max, Math.max(min, cur + delta)); render();
    onInput && onInput(cur);
    clearTimeout(el._kt); el._kt = setTimeout(() => onChange && onChange(cur), 350);
  });
  el.set = (v) => {
    if (el.dragging || (el.lastDrag && Date.now() - el.lastDrag < 1200)) return;
    cur = Math.min(max, Math.max(min, v)); render();
  };
  el.setRange = (a, b) => { min = a; max = b; render(); };
  render();
  return el;
}

/** Envio com limite de frequência: imediato + no máximo 1 a cada `interval` ms (com o último valor). */
export function throttled(fn, interval = 280) {
  let last = 0, timer = null, pendingArgs = null;
  const run = () => { last = Date.now(); timer = null; const a = pendingArgs; pendingArgs = null; fn(...a); };
  const call = (...args) => {
    pendingArgs = args;
    const wait = interval - (Date.now() - last);
    if (wait <= 0 && !timer) run();
    else if (!timer) timer = setTimeout(run, Math.max(0, wait));
  };
  call.flush = () => { if (timer) { clearTimeout(timer); run(); } };
  return call;
}

export function switchEl(checked, onChange, label = "") {
  const el = html(`<label class="switch"><input type="checkbox" ${checked ? "checked" : ""} aria-label="${esc(label)}"><span></span></label>`);
  $("input", el).addEventListener("change", (e) => onChange(e.target.checked, e));
  return el;
}

export function segmented(options, value, onChange) {
  const el = html(`<div class="seg" role="tablist">${options.map(([v, l]) => `<button type="button" data-v="${esc(v)}" class="${v === value ? "active" : ""}">${esc(l)}</button>`).join("")}</div>`);
  el.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    $$("button", el).forEach((x) => x.classList.toggle("active", x === b));
    onChange(b.dataset.v);
  });
  return el;
}

// ------------------------------------------------------------------ formatação
export function timeAgo(ts) {
  if (!ts) return "nunca";
  const s = Math.round(Date.now() / 1000 - ts);
  if (s < 60) return "agora";
  if (s < 3600) return `há ${Math.round(s / 60)} min`;
  if (s < 86400) return `há ${Math.round(s / 3600)} h`;
  return `há ${Math.round(s / 86400)} d`;
}

export function fmtDateTime(ts) {
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleString("pt-BR", { weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}

export const DAY_NAMES = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"];

export function describeDays(days) {
  const d = [...(days || [])].sort();
  if (d.length === 7) return "Todos os dias";
  if (d.join() === "0,1,2,3,4") return "Dias úteis";
  if (d.join() === "5,6") return "Fins de semana";
  return d.map((x) => DAY_NAMES[x]).join(", ");
}

export function durationLabel(s) {
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.round(s / 60)} min`;
  const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
  return m ? `${h} h ${m} min` : `${h} h`;
}
