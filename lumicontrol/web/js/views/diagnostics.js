// Diagnóstico de rede, dispositivos e logs técnicos
import { get, isDemo } from "../api.js";
import { icon } from "../icons.js";
import { $, esc, html, segmented, toast } from "../ui.js";

export const title = "Diagnóstico";

const ICONS = { ok: "check", warn: "alert", fail: "x", info: "info" };

export function render(root, { setTitle, setActions }) {
  setTitle("Diagnóstico", "Rede, comunicação com as lâmpadas e registros técnicos");
  const runBtn = html(`<button class="btn primary">${icon("pulse")}<span>Executar diagnóstico</span></button>`);
  setActions(runBtn);
  const out = html('<div></div>');
  const logsBox = html(`<div><div class="section"><h2>Logs técnicos</h2><div class="tools"></div></div>
    <div class="card"><div class="logs" aria-live="off"></div></div></div>`);
  root.append(out, logsBox);

  const run = async () => {
    runBtn.classList.add("busy"); runBtn.disabled = true;
    out.innerHTML = '<div class="card empty"><p>Verificando interfaces, UDP, multicast e dispositivos… (cerca de 5 s)</p></div>';
    try {
      const r = await get("/diagnostics");
      out.innerHTML = "";
      const sys = r.system;
      out.append(html(`<div class="card panel" style="margin-bottom:16px"><h3>${icon("monitor")}Servidor</h3>
        <dl class="kv" style="margin-top:10px"><dt>Versão</dt><dd>${esc(r.version)}</dd><dt>Sistema</dt><dd>${esc(sys.platform)} · Python ${esc(sys.python)}</dd>
        <dt>Computador</dt><dd>${esc(sys.hostname)}</dd><dt>IP principal</dt><dd>${esc(sys.primary_ip || "—")}</dd>
        <dt>Escutando em</dt><dd>${esc(sys.bind_host)}:${sys.port} ${sys.lan_access ? '<span class="badge ok">rede local liberada</span>' : '<span class="badge">somente este computador</span>'}</dd>
        ${sys.simulation ? '<dt>Modo</dt><dd><span class="badge sim">Simulação</span></dd>' : ""}</dl></div>`));
      const checks = html('<div class="card"></div>');
      r.checks.forEach((c) => checks.append(html(`<div class="check ${c.status}"><span class="ic">${icon(ICONS[c.status] || "info")}</span>
        <div><div style="font-weight:600">${esc(c.title)}</div><div class="small">${esc(c.detail)}</div>${c.hint ? `<div class="small muted" style="margin-top:4px">${esc(c.hint)}</div>` : ""}</div></div>`)));
      out.append(html('<div class="section" style="margin-top:0"><h2>Verificações</h2></div>'), checks);
      if (r.devices.length) {
        const rows = r.devices.map((d) => `<tr><td><b>${esc(d.name)}</b>${d.simulated ? ' <span class="badge sim">Sim</span>' : ""}<div class="muted small">${esc(d.model)} · fw ${esc(d.firmware || "?")}</div></td>
          <td class="tnum">${esc(d.host)}:${d.port}</td>
          <td>${d.tcp.ok ? `<span class="badge ok">OK</span> <span class="tnum small">${d.tcp.ms} ms</span>` : `<span class="badge bad">Falha</span> <span class="small">${esc(d.tcp.error || "")}</span>`}</td>
          <td>${esc(d.status)}${d.latency_ms ? `<div class="muted small tnum">${d.latency_ms} ms</div>` : ""}</td>
          <td class="small">${d.issues.length ? d.issues.map((i) => `<div>• ${esc(i)}</div>`).join("") : '<span class="muted">—</span>'}
          ${d.unsupported.length ? `<div class="muted">Comandos não suportados: ${esc(d.unsupported.join(", "))}</div>` : ""}</td></tr>`).join("");
        out.append(html('<div class="section"><h2>Dispositivos</h2></div>'), html(`<div class="card table-wrap"><table class="table"><thead><tr><th>Dispositivo</th><th>Endereço</th><th>TCP</th><th>Estado</th><th>Observações</th></tr></thead><tbody>${rows}</tbody></table></div>`));
      }
      out.append(html('<div class="section"><h2>Não encontrou suas lâmpadas?</h2></div>'), html(`<div class="card"><ol class="help">${r.help.map((h) => `<li>${esc(h)}</li>`).join("")}</ol></div>`));
      const ifs = r.interfaces.map((i) => `<tr><td>${esc(i.name)}</td><td class="tnum">${esc(i.ip)}/${i.prefix}</td><td>${i.loopback ? "loopback" : i.link_local ? "link-local" : i.private ? "privada" : "pública"}</td></tr>`).join("");
      out.append(html('<div class="section"><h2>Interfaces de rede</h2></div>'), html(`<div class="card table-wrap"><table class="table"><thead><tr><th>Interface</th><th>Endereço</th><th>Tipo</th></tr></thead><tbody>${ifs}</tbody></table></div>`));
    } catch (e) {
      out.innerHTML = "";
      out.append(html(`<div class="banner warn">${icon("alert")}<span>${esc(e.message)}</span></div>`));
    } finally { runBtn.classList.remove("busy"); runBtn.disabled = false; }
  };
  runBtn.onclick = run;
  run();

  // logs
  let level = "INFO", after = 0;
  const logsEl = $(".logs", logsBox);
  const tools = $(".tools", logsBox);
  tools.append(segmented([["DEBUG", "Tudo"], ["INFO", "Info"], ["WARNING", "Alertas"], ["ERROR", "Erros"]], level, (v) => { level = v; after = 0; logsEl.innerHTML = ""; poll(); }));
  const exp = html(`<a class="btn sm" href="/api/logs/export" download>${icon("download")}Exportar</a>`);
  if (isDemo()) exp.addEventListener("click", (e) => { e.preventDefault(); toast("Indisponível na demonstração", "info"); });
  tools.append(exp);
  const poll = async () => {
    try {
      const items = await get(`/logs?after=${after}&level=${level}&limit=400`);
      if (items.length) {
        const stick = logsEl.scrollTop + logsEl.clientHeight >= logsEl.scrollHeight - 30;
        for (const r of items) {
          const t = new Date(r.ts * 1000).toLocaleTimeString("pt-BR");
          logsEl.append(html(`<div class="${esc(r.level)}">${esc(t)} ${esc(r.level.padEnd(7))} ${esc(r.logger)}: ${esc(r.message)}</div>`));
          after = r.seq;
        }
        while (logsEl.childElementCount > 1500) logsEl.firstElementChild.remove();
        if (stick) logsEl.scrollTop = logsEl.scrollHeight;
      }
    } catch { /* ignora */ }
  };
  poll();
  const timer = setInterval(poll, 3000);
  return () => clearInterval(timer);
}
