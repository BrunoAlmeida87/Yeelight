// Configurações: aparência, rede, acesso, paleta, sistema e atualizações
import { get, patch, post } from "../api.js";
import { icon } from "../icons.js";
import { store } from "../store.js";
import { $, confirmDialog, esc, fmtDateTime, html, segmented, switchEl, toast } from "../ui.js";
import { applyTheme } from "../theme.js";

export const title = "Configurações";

const TIMEZONES = ["America/Sao_Paulo", "America/Manaus", "America/Belem", "America/Fortaleza", "America/Recife", "America/Bahia",
  "America/Cuiaba", "America/Campo_Grande", "America/Porto_Velho", "America/Boa_Vista", "America/Rio_Branco", "America/Noronha",
  "America/Araguaina", "America/Maceio", "America/Santarem", "Europe/Lisbon", "UTC"];

async function savePatch(data, msg = "Configuração salva") {
  try { store.settings = await patch("/settings", data); toast(msg); return true; } catch (e) { toast(e.message, "err"); return false; }
}

export function render(root, { setTitle }) {
  setTitle("Configurações", `LumiControl ${store.version}`);
  const grid = html('<div class="settings-grid"></div>');
  root.append(grid);
  const local = !!store.auth.local;

  // ---------------- Aparência e geral
  const general = html(`<div class="card panel"><h3>${icon("palette")}Aparência e geral</h3><p class="hint">Preferências salvas no servidor.</p>
    <div class="setting"><div class="grow"><div class="t">Tema</div></div><span data-theme></span></div>
    <div class="setting"><div class="grow"><div class="t">Fuso horário</div><div class="hint">Usado pelas automações</div></div>
      <select class="input" style="width:auto" data-tz>${TIMEZONES.map((t) => `<option ${t === store.settings.timezone ? "selected" : ""}>${t}</option>`).join("")}</select></div>
    <div class="setting"><div class="grow"><div class="t">Transição padrão</div><div class="hint">Duração usada quando nenhuma é informada</div></div>
      <select class="input" style="width:auto" data-tr>${[[0, "Instantânea"], [400, "0,4 s"], [1000, "1 s"], [2000, "2 s"], [4000, "4 s"]].map(([v, l]) => `<option value="${v}" ${v === store.settings.default_transition_ms ? "selected" : ""}>${l}</option>`).join("")}</select></div></div>`);
  $("[data-theme]", general).append(segmented([["auto", "Automático"], ["light", "Claro"], ["dark", "Escuro"]], store.settings.theme || "auto", async (v) => {
    applyTheme(v); localStorage.setItem("lumi.theme", v); await savePatch({ theme: v }, "Tema aplicado");
  }));
  $("[data-tz]", general).addEventListener("change", (e) => savePatch({ timezone: e.target.value }));
  $("[data-tr]", general).addEventListener("change", (e) => { localStorage.removeItem("lumi.transition"); savePatch({ default_transition_ms: Number(e.target.value) }); });
  grid.append(general);

  // ---------------- Rede
  const net = html(`<div class="card panel"><h3>${icon("wifi")}Rede</h3><p class="hint">Endereços de acesso e interface usada para encontrar as lâmpadas.</p><div data-c>Carregando…</div></div>`);
  grid.append(net);
  get("/network").then((n) => {
    const c = $("[data-c]", net);
    const ifs = n.interfaces.filter((i) => i.usable);
    c.innerHTML = `
      <div class="setting"><div class="grow"><div class="t">Neste computador</div><span class="url">${esc(n.urls.local)}</span></div></div>
      <div class="setting"><div class="grow"><div class="t">Celular e outros dispositivos</div>
        ${n.urls.lan_enabled ? n.urls.lan.map((u) => `<span class="url" style="margin:4px 4px 0 0">${esc(u)}</span>`).join("") || '<span class="hint">Nenhum IP de rede local encontrado.</span>' : '<div class="hint">Acesso pela rede local desativado. Ative em “Acesso pela rede local”.</div>'}
        <div class="hint" style="margin-top:6px">O celular precisa estar na mesma rede Wi-Fi. No celular, use “Adicionar à tela inicial” para instalar o app.</div></div></div>
      <div class="setting"><div class="grow"><div class="t">Interface para descoberta</div><div class="hint">Escolha manualmente se houver VPN ou máquinas virtuais</div></div>
        <select class="input" style="width:auto;max-width:220px" data-if><option value="auto">Automática</option>${ifs.map((i) => `<option value="${esc(i.ip)}" ${i.ip === n.selected ? "selected" : ""}>${esc(i.name)} (${esc(i.ip)})</option>`).join("")}</select></div>`;
    $("[data-if]", c).addEventListener("change", (e) => savePatch({ network_interface: e.target.value }, "Interface atualizada — nova busca na próxima varredura"));
  }).catch((e) => { $("[data-c]", net).textContent = e.message; });

  // ---------------- Acesso e segurança
  const sec = html(`<div class="card panel"><h3>${icon("shield")}Acesso pela rede local</h3>
    <p class="hint">Por segurança, o LumiControl aceita conexões apenas deste computador até que você defina uma senha e libere o acesso. Nunca exponha o servidor à internet nem configure redirecionamento de portas no roteador.</p><div data-c></div></div>`);
  grid.append(sec);
  const renderSec = (sys) => {
    const c = $("[data-c]", sec);
    c.innerHTML = "";
    const pwSet = store.settings.password_set;
    const pwForm = html(`<form class="setting" style="flex-wrap:wrap"><div class="grow" style="min-width:200px"><div class="t">Senha de acesso ${pwSet ? '<span class="badge ok">definida</span>' : '<span class="badge warn">não definida</span>'}</div>
      ${!local && pwSet ? '<input class="input" type="password" data-cur placeholder="Senha atual" autocomplete="current-password" style="margin-top:8px">' : ""}
      <input class="input" type="password" data-new placeholder="Nova senha (mín. 8 caracteres)" autocomplete="new-password" style="margin-top:8px" minlength="8" required></div>
      <button class="btn">${pwSet ? "Alterar" : "Definir"}</button></form>`);
    pwForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await post("/auth/password", { current: $("[data-cur]", pwForm)?.value || null, new: $("[data-new]", pwForm).value });
        store.settings.password_set = true; toast("Senha salva. Sessões anteriores foram encerradas."); renderSec(sys);
      } catch (er) { toast(er.message, "err", 5000); }
    });
    c.append(pwForm);
    const lanRow = html(`<div class="setting"><div class="grow"><div class="t">Permitir acesso pela rede local</div>
      <div class="hint">${sys.lan_enabled ? "Ativo: o servidor aceita conexões da rede doméstica (com senha)." : "Desativado: apenas este computador."} Requer reinício.${local ? "" : " Só pode ser alterado no computador do servidor."}</div></div></div>`);
    const sw = switchEl(sys.lan_enabled, async (v, ev) => {
      try {
        await post("/system/lan", { enabled: v });
        toast("Configuração salva. Reinicie o servidor para aplicar.", "warn", 6000);
        restartBtn.classList.remove("hidden");
      } catch (er) { ev.target.checked = !v; toast(er.message, "err", 6000); }
    }, "Acesso pela rede local");
    if (!local) $("input", sw).disabled = true;
    lanRow.append(sw);
    c.append(lanRow);
    const sessions = html(`<div class="setting"><div class="grow"><div class="t">Sessões conectadas</div><div class="hint">${sys.sessions} sessão(ões) ativa(s) de outros dispositivos</div></div><button class="btn sm">Encerrar todas</button></div>`);
    $("button", sessions).onclick = async () => { await post("/auth/revoke-all"); toast("Sessões encerradas"); };
    c.append(sessions);
    const restartBtn = html(`<button class="btn primary hidden" style="margin-top:10px">${icon("refresh")}Reiniciar servidor agora</button>`);
    restartBtn.onclick = restart;
    c.append(restartBtn);
    if (!local) {
      const lo = html(`<button class="btn" style="margin-top:10px">${icon("logout")}Sair deste dispositivo</button>`);
      lo.onclick = async () => { await post("/auth/logout"); location.reload(); };
      c.append(lo);
    }
  };

  // ---------------- Paleta
  const pal = html(`<div class="card panel"><h3>${icon("drop")}Cores favoritas</h3><p class="hint">Toque em uma cor para removê-la.</p><div class="palette" style="justify-content:flex-start"></div></div>`);
  const renderPal = () => {
    const box = $(".palette", pal);
    box.innerHTML = (store.settings.favorite_colors || []).map((c) => `<button class="swatch" data-c="${esc(c)}" style="background:${esc(c)}" aria-label="Remover ${esc(c)}"></button>`).join("") +
      '<label class="swatch add" title="Adicionar cor"><input type="color" style="opacity:0;position:absolute;inset:0;cursor:pointer" value="#ff8a3d">' + icon("plus") + "</label>";
    $("input", box).addEventListener("change", async (e) => {
      const colors = [...new Set([...(store.settings.favorite_colors || []), e.target.value])].slice(-24);
      if (await savePatch({ favorite_colors: colors }, "Cor adicionada")) renderPal();
    });
  };
  $(".palette", pal).addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-c]"); if (!b) return;
    const colors = (store.settings.favorite_colors || []).filter((c) => c !== b.dataset.c);
    if (await savePatch({ favorite_colors: colors }, "Cor removida")) renderPal();
  });
  renderPal();
  grid.append(pal);

  // ---------------- Sistema
  const sysp = html(`<div class="card panel"><h3>${icon("settings")}Sistema e atualizações</h3><p class="hint">Atualizações vêm das releases do repositório no GitHub. Suas configurações, dispositivos, ambientes, cenas e automações são preservados e um backup é feito antes.</p><div data-c>Carregando…</div></div>`);
  grid.append(sysp);

  async function restart() {
    if (!await confirmDialog("Reiniciar o servidor LumiControl agora? A interface se reconectará automaticamente.", { ok: "Reiniciar" })) return;
    try { const r = await post("/system/restart"); toast(r.managed ? "Reiniciando…" : "Servidor encerrado: inicie novamente com iniciar.bat", "info", 6000); } catch (er) { toast(er.message, "err"); }
  }

  get("/system").then((sys) => {
    renderSec(sys);
    const c = $("[data-c]", sysp);
    c.innerHTML = `
      <div class="setting"><div class="grow"><div class="t">Versão instalada</div><div class="hint">${esc(sys.version)} · em execução há ${Math.round(sys.uptime_s / 60)} min</div></div><button class="btn sm" data-a="check">${icon("refresh")}Verificar</button></div>
      <div data-upd></div>
      <div class="setting"><div class="grow"><div class="t">Iniciar com o Windows</div><div class="hint">${sys.autostart_available ? "Inicia o LumiControl ao entrar no Windows (sem janela)" : "Disponível apenas no Windows"}</div></div><span data-auto></span></div>
      <div class="setting"><div class="grow"><div class="t">Backups</div><div class="hint" data-bk>—</div></div><button class="btn sm" data-a="backup">${icon("download")}Criar backup</button></div>
      <div class="setting"><div class="grow"><div class="t">Servidor</div><div class="hint">Reiniciar aplica alterações de rede</div></div>
        <button class="btn sm" data-a="restart" ${local ? "" : "disabled"}>${icon("refresh")}Reiniciar</button></div>
      <p class="hint" style="margin-top:12px">Documentação da API: <a href="/api/docs" target="_blank" rel="noopener">/api/docs</a> · Repositório: <a href="https://github.com/${esc(sys.repository)}" target="_blank" rel="noopener">${esc(sys.repository)}</a></p>`;
    const auto = switchEl(sys.autostart, async (v, ev) => {
      try { const r = await post("/system/autostart", { enabled: v }); if (!r.ok) throw new Error(r.error); toast(v ? "Iniciará com o Windows" : "Inicialização automática desativada"); } catch (er) { ev.target.checked = !v; toast(er.message, "err"); }
    }, "Iniciar com o Windows");
    if (!sys.autostart_available || !local) $("input", auto).disabled = true;
    $("[data-auto]", c).append(auto);
    const upd = $("[data-upd]", c);
    const showUpdate = (info) => {
      if (!info) { upd.innerHTML = ""; return; }
      if (!info.ok) { upd.innerHTML = `<p class="hint">${esc(info.error || "Não foi possível verificar.")}</p>`; return; }
      if (!info.newer) { upd.innerHTML = `<p class="hint">Você está na versão mais recente (${esc(info.latest)}).</p>`; return; }
      upd.innerHTML = `<div class="banner info" style="margin:8px 0">${icon("download")}<span class="grow">Versão <b>${esc(info.latest)}</b> disponível${info.published_at ? ` (${new Date(info.published_at).toLocaleDateString("pt-BR")})` : ""}.</span>
        <a class="btn sm" href="${esc(info.url)}" target="_blank" rel="noopener">Notas</a>${local ? '<button class="btn sm primary" data-a="apply">Atualizar</button>' : ""}</div>`;
    };
    showUpdate(sys.update);
    const loadBackups = async () => {
      try {
        const b = await get("/system/backups");
        $("[data-bk]", c).innerHTML = `${b.database.length} backup(s) do banco · ${b.updates.length} de atualização` +
          (b.updates.length && local ? ` · último: v${esc(b.updates[0].version)} em ${fmtDateTime(b.updates[0].created_at)} <button class="btn sm ghost" data-a="rollback">Restaurar</button>` : "");
      } catch { /* ignora */ }
    };
    loadBackups();
    c.addEventListener("click", async (e) => {
      const b = e.target.closest("[data-a]"); if (!b) return;
      const a = b.dataset.a;
      try {
        if (a === "check") { b.classList.add("busy"); showUpdate(await get("/system/update/check")); b.classList.remove("busy"); }
        if (a === "backup") { const r = await post("/system/backup"); toast(`Backup criado: ${r.file}`); loadBackups(); }
        if (a === "restart") restart();
        if (a === "apply") {
          if (!await confirmDialog("Baixar e instalar a nova versão? Um backup completo será criado antes e o servidor será reiniciado.", { ok: "Atualizar" })) return;
          b.disabled = true; b.textContent = "Atualizando…";
          const r = await post("/system/update/apply");
          if (r.ok) toast(`Atualizado para ${r.version}. Reiniciando…`, "ok", 8000); else toast(r.error, "err", 8000);
          b.disabled = false; b.textContent = "Atualizar";
        }
        if (a === "rollback") {
          if (!await confirmDialog("Restaurar o último backup (programa e banco de dados)? Alterações feitas depois do backup serão perdidas.", { ok: "Restaurar", danger: true })) return;
          const r = await post("/system/rollback", {});
          toast(r.ok ? "Backup restaurado. Reiniciando…" : r.error, r.ok ? "ok" : "err", 8000);
        }
      } catch (er) { b.classList.remove("busy"); toast(er.message, "err", 6000); }
    });
  }).catch((e) => { $("[data-c]", sysp).textContent = e.message; });
}
