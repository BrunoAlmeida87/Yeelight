// Ações compartilhadas entre telas
import { isDemo, post } from "../api.js";
import { icon } from "../icons.js";
import { commandTarget, store, targetIds } from "../store.js";
import { $, esc, html, openSheet, reportBulk, toast } from "../ui.js";
import { transitionMs } from "../components.js";

export async function discover(btn) {
  btn?.classList.add("busy");
  if (btn) btn.disabled = true;
  try {
    const before = store.devices.size;
    const r = await post("/discover");
    const y = r.yeelight || {};
    await new Promise((res) => setTimeout(res, 300));
    const added = store.devices.size - before;
    if (y.error) toast(`Falha na busca: ${y.error}`, "err", 6000);
    else if (!y.found?.length) toast("Nenhum dispositivo respondeu. Veja o Diagnóstico para orientações.", "warn", 6000);
    else toast(`${y.found.length} dispositivo(s) encontrados${added > 0 ? `, ${added} novo(s)` : ""}.`);
  } catch (e) { toast(e.message, "err"); } finally {
    btn?.classList.remove("busy");
    if (btn) btn.disabled = false;
  }
}

export function addManual() {
  const body = html(`<form>
    <p class="hint" style="margin-top:0">Use quando a busca automática não encontrar a lâmpada (por exemplo, quando o multicast é bloqueado pelo roteador). O IP aparece no app Yeelight ou na lista de clientes do roteador. Recomenda-se reservar o IP (DHCP fixo) no roteador.</p>
    <div class="row-fields"><div class="field"><label>Endereço IP</label><input class="input" name="host" placeholder="192.168.0.50" inputmode="decimal" required></div>
    <div class="field"><label>Porta (opcional)</label><input class="input" name="port" placeholder="55443" inputmode="numeric"></div></div>
    <div class="err"></div></form>`);
  const foot = html(`<div style="display:contents"><button class="btn" data-c>Cancelar</button><button class="btn primary" data-ok>${icon("plus")}Adicionar</button></div>`);
  const s = openSheet({ title: "Adicionar por IP", body, foot });
  setTimeout(() => $("input", body).focus(), 150);
  const submit = async (e) => {
    e?.preventDefault();
    const host = body.host.value.trim();
    const port = body.port.value.trim() ? Number(body.port.value) : null;
    const okBtn = $("[data-ok]", foot);
    okBtn.disabled = true; okBtn.classList.add("busy");
    $(".err", body).textContent = "Procurando…";
    try {
      const d = await post("/devices/manual", { host, port });
      toast(`${d.name} adicionado`);
      s.close();
    } catch (er) { $(".err", body).textContent = er.message; } finally { okBtn.disabled = false; okBtn.classList.remove("busy"); }
  };
  body.addEventListener("submit", submit);
  $("[data-ok]", foot).onclick = submit;
  $("[data-c]", foot).onclick = () => s.close();
}

export async function allPower(on, target = { type: "all" }) {
  const ids = targetIds(target).filter((id) => store.devices.get(id)?.status === "online");
  if (!ids.length) { toast("Nenhum dispositivo online.", "warn"); return; }
  const r = await commandTarget(target, { power: on, transition_ms: transitionMs() }, ids);
  reportBulk(r, on ? "Luzes ligadas" : "Luzes desligadas");
}

export async function applyScene(scene, el) {
  el?.classList.add("running");
  try {
    const r = await post(`/scenes/${scene.id}/apply`);
    reportBulk(r, `Cena “${scene.name}” ativada`);
  } catch (e) { toast(e.message, "err"); } finally { setTimeout(() => el?.classList.remove("running"), 600); }
}

export function emptyDevices() {
  const el = html(`<div class="card empty">
    ${icon("bulb")}
    <h3>Nenhuma lâmpada encontrada ainda</h3>
    <p>O LumiControl procura lâmpadas Yeelight na sua rede automaticamente.<br>
    Antes, ative o <b>Controle LAN</b> de cada lâmpada no aplicativo Yeelight.</p>
    <div class="chips" style="justify-content:center">
      <button class="btn primary" data-a="discover">${icon("search")}Buscar agora</button>
      <button class="btn" data-a="manual">${icon("plus")}Adicionar por IP</button>
      <a class="btn ghost" href="#/diagnostics">${icon("pulse")}Diagnóstico</a>
    </div></div>`);
  el.addEventListener("click", (e) => {
    const a = e.target.closest("[data-a]")?.dataset.a;
    if (a === "discover") discover(e.target.closest("button"));
    if (a === "manual") addManual();
  });
  return el;
}

export function sceneSwatch(scene) {
  return `<span class="sw" style="background:${esc(scene.color)}">${icon(scene.icon || "scene")}</span>`;
}

export function banners() {
  const box = html("<div></div>");
  if (store.simulation) {
    box.append(html(isDemo()
      ? `<div class="banner sim">${icon("sim")}<span class="grow"><b>Demonstração com dispositivos simulados.</b> Nada aqui controla lâmpadas reais; para isso, instale o LumiControl no seu computador.</span><a class="btn sm" href="https://github.com/BrunoAlmeida87/Yeelight#instala%C3%A7%C3%A3o" target="_blank" rel="noopener">Instalar</a></div>`
      : `<div class="banner sim">${icon("sim")}<span class="grow"><b>Modo de simulação.</b> Os dispositivos marcados como SIMULADO não são lâmpadas reais.</span></div>`));
  }
  if (store.update?.newer) {
    box.append(html(`<div class="banner info">${icon("download")}<span class="grow">Nova versão ${esc(store.update.latest)} disponível.</span><a class="btn sm" href="#/settings">Ver</a></div>`));
  }
  if (location.protocol === "http:" && !["localhost", "127.0.0.1"].includes(location.hostname) && !localStorage.getItem("lumi.httpNotice")) {
    const b = html(`<div class="banner warn">${icon("shield")}<span class="grow">Conexão local sem HTTPS: use somente na sua rede doméstica.</span><button class="btn sm ghost">Ok</button></div>`);
    $("button", b).onclick = () => { localStorage.setItem("lumi.httpNotice", "1"); b.remove(); };
    box.append(b);
  }
  return box;
}
