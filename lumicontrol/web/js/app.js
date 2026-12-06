// Inicialização, navegação e estrutura da aplicação
import "./theme.js";
import { get, isDemo, Live, post } from "./api.js";
import { icon } from "./icons.js";
import { handleEvent, load, on, store } from "./store.js";
import { $, $$, esc, html, toast } from "./ui.js";
import { applyTheme } from "./theme.js";
import * as home from "./views/home.js";
import * as devices from "./views/devices.js";
import * as rooms from "./views/rooms.js";
import * as scenes from "./views/scenes.js";
import * as automations from "./views/automations.js";
import * as diagnostics from "./views/diagnostics.js";
import * as settings from "./views/settings.js";

const ROUTES = {
  home: { view: home, label: "Início", icon: "home" },
  devices: { view: devices, label: "Dispositivos", icon: "bulb" },
  rooms: { view: rooms, label: "Ambientes", icon: "rooms" },
  scenes: { view: scenes, label: "Cenas", icon: "scene" },
  automations: { view: automations, label: "Automações", icon: "clock" },
  diagnostics: { view: diagnostics, label: "Diagnóstico", icon: "pulse" },
  settings: { view: settings, label: "Configurações", icon: "settings" },
  more: { view: null, label: "Mais", icon: "more" },
};
const SIDEBAR = ["home", "devices", "rooms", "scenes", "automations", "diagnostics", "settings"];
const TABS = ["home", "rooms", "scenes", "automations", "more"];

let cleanup = null;

function shell() {
  const app = html(`<div class="app">
    <aside class="sidebar">
      <div class="brand"><img src="assets/logo.svg" alt=""><b>Lumi<span>Control</span></b></div>
      ${SIDEBAR.map((r) => `<a class="nav-item" href="#/${r}" data-r="${r}">${icon(ROUTES[r].icon)}<span>${ROUTES[r].label}</span></a>`).join("")}
      <div class="spacer"></div>
      <div class="server-pill"><span class="dot" data-conn></span><span data-conn-text>Conectando…</span></div>
    </aside>
    <main class="main"><header class="topbar"><div><h1 data-title></h1><div class="sub" data-sub></div></div><div class="actions" data-actions></div></header>
      <div data-conn-banner></div><div data-view></div></main>
    <nav class="tabbar">${TABS.map((r) => `<a href="#/${r}" data-r="${r}">${icon(ROUTES[r].icon)}<span>${ROUTES[r].label}</span></a>`).join("")}</nav>
  </div>`);
  document.body.innerHTML = "";
  document.body.append(app);
}

function moreView(root, { setTitle }) {
  setTitle("Mais", `LumiControl ${store.version}`);
  const items = [["devices", "Dispositivos", "Buscar, adicionar e gerenciar lâmpadas"], ["diagnostics", "Diagnóstico", "Rede, comunicação e logs"],
    ["settings", "Configurações", "Tema, rede, acesso e atualizações"]];
  root.append(html(`<div class="card list">${items.map(([r, t, s]) => `<a class="list-item" href="#/${r}" style="color:inherit;text-decoration:none">
    <span class="ico">${icon(ROUTES[r].icon)}</span><div class="grow"><div class="t">${t}</div><div class="s">${s}</div></div>${icon("chevron")}</a>`).join("")}</div>`));
  const s = store.summary;
  root.append(html(`<div class="card panel" style="margin-top:16px"><div class="chips"><span class="chip"><b>${s.online}</b> online</span><span class="chip"><b>${s.offline}</b> offline</span><span class="chip on"><b>${s.on}</b> ligadas</span></div></div>`));
}

function route() {
  const name = (location.hash.replace(/^#\/?/, "").split("?")[0] || "home");
  const r = ROUTES[name] ? name : "home";
  if (cleanup) { try { cleanup(); } catch (e) { console.error(e); } cleanup = null; }
  $$("[data-r]").forEach((a) => a.classList.toggle("active", a.dataset.r === r || (r === "devices" || r === "diagnostics" || r === "settings") && a.dataset.r === "more" && a.closest(".tabbar")));
  const view = $("[data-view]");
  view.innerHTML = "";
  const actions = $("[data-actions]");
  actions.innerHTML = "";
  const ctx = {
    setTitle: (t, sub = "") => { $("[data-title]").textContent = t; $("[data-sub]").textContent = sub; document.title = `${t} · LumiControl`; },
    setActions: (el) => { actions.innerHTML = ""; if (el) actions.append(el); },
  };
  try {
    cleanup = r === "more" ? moreView(view, ctx) : ROUTES[r].view.render(view, ctx);
  } catch (e) {
    console.error(e);
    view.append(html(`<div class="banner warn">${icon("alert")}<span>Erro ao exibir a tela: ${esc(e.message)}</span></div>`));
  }
  window.scrollTo({ top: 0 });
}

function connState(state) {
  store.conn = state;
  const dot = $("[data-conn]"), txt = $("[data-conn-text]"), banner = $("[data-conn-banner]");
  if (!dot) return;
  const map = { open: ["ok", "Servidor conectado"], connecting: ["warn", "Conectando…"], reconnecting: ["bad", "Reconectando…"] };
  const [cls, label] = map[state] || map.connecting;
  dot.className = "dot " + cls;
  txt.textContent = isDemo() ? "Demonstração" : label;
  banner.innerHTML = state === "reconnecting"
    ? `<div class="banner warn">${icon("wifiOff")}<span class="grow">Sem conexão com o servidor LumiControl. Tentando reconectar… O estado exibido pode estar desatualizado.</span></div>` : "";
}

function loginScreen(info) {
  document.body.innerHTML = "";
  const el = html(`<div class="login"><form class="card box">
    <img src="assets/logo.svg" alt="LumiControl"><h1>LumiControl</h1>
    <p class="muted" style="margin-top:0">${info.password_set ? "Informe a senha de acesso para controlar as luzes desta casa." : "O acesso pela rede ainda não foi configurado. No computador do servidor, abra Configurações → Acesso pela rede local e defina uma senha."}</p>
    ${info.password_set ? `<div class="field"><label>Senha</label><input class="input" type="password" autocomplete="current-password" required autofocus></div>
    <div class="err" style="min-height:20px"></div><button class="btn primary" style="width:100%">${icon("lock")}Entrar</button>` : ""}
  </form></div>`);
  document.body.append(el);
  const form = $("form", el);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("button", form);
    btn.disabled = true;
    try {
      await post("/auth/login", { password: $("input", form).value });
      location.reload();
    } catch (er) { $(".err", form).textContent = er.message; btn.disabled = false; }
  });
}

async function boot() {
  let info;
  try { info = await get("/auth/status"); } catch (e) {
    document.body.innerHTML = `<div class="login"><div class="card box"><img src="assets/logo.svg" alt=""><h1>Servidor indisponível</h1><p class="muted">${esc(e.message)}</p><button class="btn primary" onclick="location.reload()">Tentar novamente</button></div></div>`;
    return;
  }
  if (!info.authenticated) { loginScreen(info); return; }
  shell();
  await load();
  applyTheme(localStorage.getItem("lumi.theme") || store.settings.theme || "auto");
  route();
  window.addEventListener("hashchange", route);
  const live = new Live(handleEvent, (state, reconnected) => {
    connState(state);
    if (reconnected) load().catch(() => {});
  });
  live.start();
  on((kind, d) => {
    if (kind === "automation_run") toast(`Automação “${d.name}” ${d.ok ? "executada" : "executada com falhas"}`, d.ok ? "ok" : "warn");
    if (kind === "settings") applyTheme(store.settings.theme);
    if (kind === "update") toast(`Nova versão ${store.update.latest} disponível`, "info", 6000);
  });
  if ("serviceWorker" in navigator && window.isSecureContext && !isDemo()) {
    navigator.serviceWorker.register("sw.js").catch(() => {});
  }
}

window.addEventListener("lumi:unauthorized", () => { if (!isDemo()) location.reload(); });
boot();
