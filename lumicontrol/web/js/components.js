// Cartões de dispositivo, painel de controle individual e seletor de cores
import { del, patch, post } from "./api.js";
import { hexToRgb, hsvToRgb, kelvinToHex, lampColor, rgbToHex, rgbToHsv } from "./color.js";
import { icon } from "./icons.js";
import { command, effect, emit, on, roomName, store } from "./store.js";
import { $, $$, confirmDialog, esc, html, openSheet, segmented, slider, switchEl, throttled, timeAgo, toast } from "./ui.js";

const EFFECT_NAMES = () => Object.fromEntries(store.effects.map((e) => [e.id, e.name]));

export function transitionMs() {
  const v = localStorage.getItem("lumi.transition");
  return v != null ? Number(v) : (store.settings.default_transition_ms ?? 400);
}

export function statusOf(dev) {
  const pending = store.pending.get(dev.id) > 0;
  const err = store.errors.get(dev.id);
  const recentErr = err && Date.now() - err.at < 10000;
  if (dev.status === "offline") return { key: "offline", label: "Offline", dot: "bad" };
  if (dev.status === "connecting") return { key: "connecting", label: "Conectando…", dot: "warn" };
  if (pending) return { key: "pending", label: "Enviando…", dot: "warn" };
  if (recentErr) return { key: "error", label: "Erro de comunicação", dot: "bad", detail: err.message };
  const on = !!dev.state?.power;
  if (on && (dev.effect || dev.state?.flowing)) {
    return { key: "on", label: EFFECT_NAMES()[dev.effect] || "Efeito ativo", dot: "ok" };
  }
  return on ? { key: "on", label: "Ligado", dot: "ok" } : { key: "off", label: "Desligado", dot: "" };
}

// ====================================================================== cartão
export function deviceCard(dev) {
  const el = html(`<div class="dev card" data-id="${esc(dev.id)}" tabindex="0" role="button">
    <div class="head">
      <button class="bulb" type="button" aria-label="Ligar ou desligar">${icon("bulb")}</button>
      <div class="title"><div class="name"></div><div class="meta"></div></div>
      <span class="favwrap"></span>
    </div>
    <div class="bar"><i></i></div>
    <div class="status"><span class="dot"></span><span class="lbl"></span><span class="pct tnum"></span></div>
    <span class="confirm">${icon("checkCircle")}</span>
  </div>`);
  const bulb = $(".bulb", el);
  bulb.addEventListener("click", (e) => {
    e.stopPropagation();
    const d = store.devices.get(dev.id);
    if (!d || d.status !== "online") { toast(`${d?.name || "Dispositivo"} está offline.`, "warn"); return; }
    if (!d.capabilities.includes("power")) return;
    if (navigator.vibrate) navigator.vibrate(8);
    command(d.id, { power: !d.state.power, transition_ms: transitionMs() }).then((r) => {
      if (!r.ok) toast(`${d.name}: ${r.error}`, "err", 5000);
    });
  });
  el.addEventListener("click", () => openDeviceControl(dev.id));
  el.addEventListener("keydown", (e) => { if (e.key === "Enter") openDeviceControl(dev.id); });
  el.update = () => updateCard(el);
  updateCard(el);
  return el;
}

export function updateCard(el) {
  const dev = store.devices.get(el.dataset.id);
  if (!dev) return;
  const st = statusOf(dev);
  const on = dev.status === "online" && !!dev.state?.power;
  const color = lampColor(dev);
  const b = dev.state?.brightness || 0;
  el.classList.toggle("on", on);
  el.classList.toggle("offline", dev.status !== "online");
  el.classList.toggle("pending", st.key === "pending");
  el.classList.toggle("error", st.key === "error");
  el.style.setProperty("--lamp", color);
  el.style.setProperty("--glow", color);
  el.style.setProperty("--glow-o", on ? (0.18 + 0.5 * b / 100).toFixed(2) : 0);
  $(".name", el).textContent = dev.name;
  const room = roomName(dev.room_id);
  $(".meta", el).textContent = [room, dev.simulated ? "SIMULADO" : ""].filter(Boolean).join(" · ") || dev.model;
  $(".favwrap", el).innerHTML = dev.favorite ? icon("starFill", "fav") : "";
  $(".bar i", el).style.width = on ? `${b}%` : "0";
  $(".status .dot", el).className = "dot " + st.dot;
  $(".lbl", el).textContent = st.label;
  $(".lbl", el).title = st.detail || "";
  $(".pct", el).textContent = on && dev.capabilities.includes("brightness") ? `${b}%` : "";
  const conf = store.confirmed.get(dev.id);
  const ce = $(".confirm", el);
  if (conf && Date.now() - conf < 1200 && !store.pending.get(dev.id)) {
    ce.classList.add("show");
    clearTimeout(ce._t);
    ce._t = setTimeout(() => ce.classList.remove("show"), 1100);
  }
}

// ====================================================================== roda de cores
export function colorWheel({ onPick }) {
  const el = html('<div class="wheel"><canvas></canvas><div class="knob"></div></div>');
  const canvas = $("canvas", el), knob = $(".knob", el);
  let drawn = false;
  const draw = () => {
    const size = Math.max(200, Math.round(el.clientWidth * Math.min(2, window.devicePixelRatio || 1)));
    canvas.width = canvas.height = size;
    const ctx = canvas.getContext("2d");
    const img = ctx.createImageData(size, size);
    const r = size / 2;
    for (let y = 0; y < size; y++) {
      for (let x = 0; x < size; x++) {
        const dx = x - r, dy = y - r, d = Math.sqrt(dx * dx + dy * dy);
        const i = (y * size + x) * 4;
        if (d > r) { img.data[i + 3] = 0; continue; }
        const h = (Math.atan2(dy, dx) * 180 / Math.PI + 360) % 360;
        const [R, G, B] = hsvToRgb(h, Math.min(1, d / r), 1);
        img.data[i] = R; img.data[i + 1] = G; img.data[i + 2] = B;
        img.data[i + 3] = d > r - 1 ? 255 * (r - d) : 255;
      }
    }
    ctx.putImageData(img, 0, 0);
    drawn = true;
  };
  const place = (h, s) => {
    const a = h * Math.PI / 180;
    knob.style.left = `${50 + Math.cos(a) * s * 50}%`;
    knob.style.top = `${50 + Math.sin(a) * s * 50}%`;
    knob.style.background = rgbToHex(...hsvToRgb(h, s, 1));
  };
  const pick = (e, final) => {
    const rect = el.getBoundingClientRect();
    const dx = e.clientX - rect.left - rect.width / 2, dy = e.clientY - rect.top - rect.height / 2;
    const h = (Math.atan2(dy, dx) * 180 / Math.PI + 360) % 360;
    const s = Math.min(1, Math.sqrt(dx * dx + dy * dy) / (rect.width / 2));
    place(h, s);
    onPick(rgbToHex(...hsvToRgb(h, s, 1)), final);
  };
  el.dragging = false;
  el.addEventListener("pointerdown", (e) => { el.setPointerCapture(e.pointerId); el.dragging = true; pick(e, false); });
  el.addEventListener("pointermove", (e) => el.dragging && pick(e, false));
  el.addEventListener("pointerup", (e) => { if (el.dragging) { el.dragging = false; el.lastDrag = Date.now(); pick(e, true); } });
  el.set = (hex) => {
    if (!drawn) requestAnimationFrame(draw);
    if (el.dragging || (el.lastDrag && Date.now() - el.lastDrag < 1200)) return;
    const [h, s] = rgbToHsv(...hexToRgb(hex));
    place(h, s);
  };
  el.redraw = draw;
  return el;
}

// ====================================================================== painel de controle
export function openDeviceControl(id) {
  const dev = store.devices.get(id);
  if (!dev) return;
  const caps = new Set(dev.capabilities);
  const badges = `${dev.simulated ? '<span class="badge sim">Simulado</span>' : ""}`;
  const body = html('<div></div>');
  const sheet = openSheet({ title: dev.name, body, headExtra: badges, onClose: () => off() });

  // --- topo: liga/desliga + brilho
  const stateLine = html('<div class="state-line"><span class="dot"></span><span class="txt"></span></div>');
  const top = html('<div class="ctl-top"></div>');
  const powerBtn = html(`<button class="power-btn" type="button">${icon("power")}<span></span></button>`);
  powerBtn.onclick = async () => {
    const d = store.devices.get(id);
    const r = await command(id, { power: !d.state.power, transition_ms: transitionMs() });
    if (!r.ok) toast(r.error, "err", 5000);
  };
  top.append(powerBtn);
  let bright = null;
  if (caps.has("brightness")) {
    const sendB = throttled((v) => command(id, { brightness: v, transition_ms: 250 }), 280);
    bright = slider({
      min: 1, max: 100, value: dev.state.brightness || 50, iconName: "sun", format: (v) => `${v}%`,
      onInput: (v) => sendB(v),
      onChange: (v) => { sendB.flush(); command(id, { brightness: v, transition_ms: transitionMs() }).then(report); },
    });
    top.append(bright);
  }
  body.append(stateLine, top);

  // --- abas
  const tabs = [];
  if (caps.has("color_temp")) tabs.push(["white", "Branco"]);
  if (caps.has("rgb") || caps.has("hsv")) tabs.push(["color", "Cor"]);
  tabs.push(["effects", "Efeitos"]);
  tabs.push(["settings", "Ajustes"]);
  const panes = {};
  const colorMode = ["rgb", "hsv"].includes(dev.state?.color_mode) && tabs.some(([k]) => k === "color");
  const firstTab = colorMode ? "color" : tabs[0][0];
  const tabBar = segmented(tabs, firstTab, (v) => show(v));
  tabBar.style.marginBottom = "16px";
  body.append(tabBar);
  const show = (k) => { Object.entries(panes).forEach(([kk, p]) => p.classList.toggle("hidden", kk !== k)); if (k === "color") wheel?.redraw(); };

  // Branco
  let ct = null;
  if (caps.has("color_temp")) {
    const p = html("<div></div>");
    const sendCt = throttled((v) => command(id, { color_temp: v, transition_ms: 250 }), 300);
    ct = slider({
      min: dev.ct_min, max: dev.ct_max, step: 50, value: dev.state.color_temp || 4000, cls: "ct", iconName: "temp",
      format: (v) => `${v} K`,
      onInput: (v) => sendCt(v),
      onChange: (v) => { sendCt.flush(); command(id, { color_temp: v, transition_ms: transitionMs() }).then(report); },
    });
    ct.style.setProperty("--ct-a", kelvinToHex(dev.ct_min));
    ct.style.setProperty("--ct-b", kelvinToHex(dev.ct_max));
    ct.style.color = "#1a1308";
    p.append(ct);
    const presets = [["Vela", 1900], ["Quente", 2700], ["Neutro", 4000], ["Dia", 5500]]
      .map(([n, k]) => [n, Math.min(dev.ct_max, Math.max(dev.ct_min, k))])
      .filter(([, k], i, arr) => arr.findIndex(([, k2]) => k2 === k) === i);
    const pr = html(`<div class="ct-presets" style="grid-template-columns:repeat(${presets.length},1fr)">${presets.map(([n, k]) => `<button type="button" data-k="${k}"><i style="background:${kelvinToHex(k)}"></i>${n}</button>`).join("")}</div>`);
    pr.addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      command(id, { color_temp: Number(b.dataset.k), transition_ms: transitionMs() }).then(report);
    });
    p.append(pr);
    panes.white = p;
    body.append(p);
  }

  // Cor
  let wheel = null;
  if (caps.has("rgb") || caps.has("hsv")) {
    const p = html('<div class="hidden"></div>');
    const sendC = throttled((hex) => command(id, { rgb: hex, transition_ms: 250 }), 300);
    wheel = colorWheel({
      onPick: (hex, final) => {
        if (final) { sendC.flush(); command(id, { rgb: hex, transition_ms: transitionMs() }).then(report); } else sendC(hex);
      },
    });
    const ww = html('<div class="wheel-wrap"></div>');
    ww.append(wheel);
    p.append(ww);
    const pal = html('<div class="palette"></div>');
    const renderPalette = () => {
      const colors = store.settings.favorite_colors || [];
      pal.innerHTML = colors.map((c) => `<button type="button" class="swatch" data-c="${esc(c)}" style="background:${esc(c)}" aria-label="Cor ${esc(c)}"></button>`).join("") +
        `<button type="button" class="swatch add" title="Adicionar cor atual à paleta" aria-label="Adicionar cor atual">${icon("plus")}</button>`;
    };
    renderPalette();
    pal.addEventListener("click", async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      if (b.classList.contains("add")) {
        const d = store.devices.get(id);
        const c = d.state.rgb || "#ffffff";
        const colors = [...new Set([...(store.settings.favorite_colors || []), c])].slice(-24);
        try { store.settings = await patch("/settings", { favorite_colors: colors }); renderPalette(); toast("Cor adicionada à paleta"); } catch (er) { toast(er.message, "err"); }
        return;
      }
      wheel.set(b.dataset.c);
      command(id, { rgb: b.dataset.c, transition_ms: transitionMs() }).then(report);
    });
    p.append(html('<div class="label" style="text-align:center;margin:4px 0 10px">Cores favoritas</div>'), pal);
    panes.color = p;
    body.append(p);
  }

  // Efeitos
  {
    const p = html('<div class="hidden"></div>');
    const hasFlow = caps.has("flow");
    const list = store.effects.filter((e) => hasFlow || e.timed);
    const durSel = html(`<div class="field"><label>Duração (efeitos graduais)</label><select class="input">
      ${[[60, "1 minuto"], [300, "5 minutos"], [600, "10 minutos"], [900, "15 minutos"], [1800, "30 minutos"], [3600, "1 hora"]].map(([v, l]) => `<option value="${v}" ${v === 900 ? "selected" : ""}>${l}</option>`).join("")}
      </select></div>`);
    const grid = html(`<div class="effects">${list.map((e) => `<button type="button" class="effect" data-e="${e.id}"><b>${esc(e.name)}</b><span>${esc(e.description)}</span></button>`).join("")}</div>`);
    const stop = html(`<button class="btn" type="button" style="margin-top:12px;width:100%">${icon("pause")}Parar efeito</button>`);
    grid.addEventListener("click", async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      const info = store.effects.find((x) => x.id === b.dataset.e);
      const payload = { effect: info.id };
      if (info.timed) payload.duration_s = Number($("select", durSel).value);
      const r = await effect(id, payload);
      if (r.ok) toast(`${info.name} iniciado`); else toast(r.error, "err", 5000);
    });
    stop.onclick = async () => { const r = await effect(id, { effect: "stop" }); if (!r.ok) toast(r.error, "err"); };
    if (!hasFlow) p.append(html('<p class="hint">Este modelo não executa animações no próprio dispositivo; os efeitos graduais são conduzidos pelo servidor.</p>'));
    p.append(durSel, grid, stop);
    panes.effects = p;
    body.append(p);
  }

  // Ajustes
  {
    const p = html('<div class="hidden"></div>');
    const tr = segmented([["0", "Instantânea"], ["400", "Suave"], ["1500", "Lenta"], ["4000", "Muito lenta"]], String(transitionMs()), (v) => {
      localStorage.setItem("lumi.transition", v);
      toast("Transição ajustada");
    });
    const trField = html('<div class="field"><label>Transição dos comandos (neste aparelho)</label></div>');
    trField.append(tr);
    const nameForm = html(`<form class="field"><label>Nome</label><div style="display:flex;gap:8px"><input class="input" maxlength="60" value="${esc(dev.name)}"><button class="btn">Salvar</button></div>
      ${caps.has("name") ? '<label class="check-row" style="padding:4px 0"><input type="checkbox" checked> <span class="small">Gravar também na lâmpada (aparece no app Yeelight)</span></label>' : ""}</form>`);
    nameForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const name = $("input.input", nameForm).value.trim();
      if (!name) return;
      const sync = !!$('input[type="checkbox"]', nameForm)?.checked;
      try {
        const r = await patch(`/devices/${encodeURIComponent(id)}`, { name, sync_name: sync });
        toast(r.warning || "Nome atualizado", r.warning ? "warn" : "ok", 5000);
        $(".sh-head h2", sheet.el).textContent = name;
      } catch (er) { toast(er.message, "err"); }
    });
    const roomSel = html(`<div class="field"><label>Ambiente</label><select class="input"><option value="">Sem ambiente</option>
      ${store.rooms.map((r) => `<option value="${r.id}" ${r.id === dev.room_id ? "selected" : ""}>${esc(r.name)}</option>`).join("")}</select></div>`);
    $("select", roomSel).addEventListener("change", async (e) => {
      const v = e.target.value;
      try { await patch(`/devices/${encodeURIComponent(id)}`, v ? { room_id: Number(v) } : { clear_room: true }); toast("Ambiente atualizado"); } catch (er) { toast(er.message, "err"); }
    });
    const favRow = html('<div class="setting"><div class="grow"><div class="t">Favorito</div><div class="hint">Aparece no topo da tela inicial</div></div></div>');
    favRow.append(switchEl(dev.favorite, async (v) => {
      try { await patch(`/devices/${encodeURIComponent(id)}`, { favorite: v }); } catch (er) { toast(er.message, "err"); }
    }, "Favorito"));
    const actions = html('<div class="chips" style="margin:14px 0"></div>');
    const mk = (ic, label, fn) => { const b = html(`<button class="btn sm" type="button">${icon(ic)}${label}</button>`); b.onclick = fn; actions.append(b); };
    if (caps.has("default")) {
      mk("star", "Definir estado atual como padrão ao ligar", async () => {
        const r = await post(`/devices/${encodeURIComponent(id)}/default`);
        toast(r.ok ? "Estado padrão gravado na lâmpada" : r.error, r.ok ? "ok" : "err");
      });
    }
    mk("refresh", "Atualizar estado", async () => {
      const r = await post(`/devices/${encodeURIComponent(id)}/refresh`);
      toast(r.ok ? "Estado atualizado" : r.error, r.ok ? "ok" : "err");
    });
    mk("wifi", "Reconectar", async () => { await post(`/devices/${encodeURIComponent(id)}/reconnect`); toast("Reconexão solicitada"); });
    mk("pulse", "Testar comunicação", async () => {
      const r = await post(`/devices/${encodeURIComponent(id)}/diagnose`);
      toast(r.command_ok ? `OK — conexão ${r.tcp_connect_ms} ms, resposta ${r.response_ms} ms` : `Falha: ${r.error}`, r.command_ok ? "ok" : "err", 6000);
    });
    const info = html('<dl class="kv"></dl>');
    const removeBtn = html(`<button class="btn danger sm" type="button" style="margin-top:16px">${icon("trash")}Remover dispositivo</button>`);
    removeBtn.onclick = async () => {
      if (!await confirmDialog(`Remover "${dev.name}"? Ele poderá ser encontrado novamente na próxima busca.`, { danger: true, ok: "Remover" })) return;
      try { await del(`/devices/${encodeURIComponent(id)}`); sheet.close(); toast("Dispositivo removido"); } catch (er) { toast(er.message, "err"); }
    };
    p.append(trField, nameForm, roomSel, favRow, actions, html('<div class="label" style="margin:8px 0">Informações técnicas</div>'), info, removeBtn);
    panes.settings = p;
    body.append(p);
    p.renderInfo = () => {
      const d = store.devices.get(id);
      if (!d) return;
      info.innerHTML = `
        <dt>Modelo</dt><dd>${esc(d.model)}</dd>
        <dt>Firmware</dt><dd>${esc(d.firmware || "—")}</dd>
        <dt>Endereço</dt><dd>${esc(d.host)}:${d.port}</dd>
        <dt>Identificador</dt><dd class="small">${esc(d.native_id)}</dd>
        <dt>Nome na lâmpada</dt><dd>${esc(d.device_name || "—")}</dd>
        <dt>Temperatura</dt><dd>${d.capabilities.includes("color_temp") ? `${d.ct_min}–${d.ct_max} K` : "não suportada"}</dd>
        <dt>Resposta</dt><dd>${d.latency_ms != null ? d.latency_ms + " ms" : "—"}</dd>
        <dt>Visto</dt><dd>${timeAgo(d.last_seen)}</dd>
        <dt>Recursos</dt><dd class="caps">${d.capabilities.map((c) => `<span class="badge">${esc(c)}</span>`).join("")}</dd>
        ${d.last_error ? `<dt>Último erro</dt><dd class="err">${esc(d.last_error)}</dd>` : ""}`;
    };
  }
  show(firstTab);

  function report(r) { if (r && !r.ok) toast(r.error, "err", 5000); }

  const update = () => {
    const d = store.devices.get(id);
    if (!d) { sheet.close(); return; }
    const st = statusOf(d);
    const color = lampColor(d);
    sheet.el.style.setProperty("--lamp", color);
    const isOn = d.status === "online" && !!d.state.power;
    powerBtn.classList.toggle("on", isOn);
    $("span", powerBtn).textContent = isOn ? "Ligado" : "Desligado";
    powerBtn.disabled = d.status !== "online";
    $(".dot", stateLine).className = "dot " + st.dot;
    $(".txt", stateLine).textContent = st.detail ? `${st.label}: ${st.detail}` : st.label +
      (d.status === "offline" && d.last_error ? ` — ${d.last_error}` : "");
    if (bright) { bright.set(d.state.brightness || 1); bright.classList.toggle("disabled", d.status !== "online"); }
    if (ct) { ct.set(d.state.color_temp || 4000); ct.classList.toggle("disabled", d.status !== "online"); }
    if (wheel) wheel.set(d.state.color_mode === "hsv" && d.state.hue != null ? rgbToHex(...hsvToRgb(d.state.hue, (d.state.saturation ?? 100) / 100, 1)) : (d.state.rgb || "#ffffff"));
    $$(".effect", panes.effects).forEach((b) => b.classList.toggle("active", b.dataset.e === d.effect));
    panes.settings.renderInfo();
  };
  update();
  const off = on((kind, did) => { if ((kind === "device" || kind === "devices") && (!did || did === id)) update(); if (kind === "devices" && !store.devices.get(id)) sheet.close(); });
  emit("noop");
}
