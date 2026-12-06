// Editores reutilizáveis: alvo (dispositivos) e estado de iluminação
import { kelvinToHex } from "../color.js";
import { devicesSorted, store } from "../store.js";
import { $, $$, esc, html } from "../ui.js";

export function targetLabel(t) {
  if (!t || t.type === "all") return "Todos os dispositivos";
  if (t.type === "favorites") return "Favoritos";
  if (t.type === "room") return store.rooms.find((r) => r.id === t.id)?.name || "Ambiente removido";
  if (t.type === "group") return store.groups.find((g) => g.id === t.id)?.name || "Grupo removido";
  const names = (t.ids || []).map((id) => store.devices.get(id)?.name).filter(Boolean);
  return names.length > 2 ? `${names.slice(0, 2).join(", ")} +${names.length - 2}` : names.join(", ") || "Nenhum dispositivo";
}

export function targetPicker(target = { type: "all" }) {
  const opts = [["all", "Todos os dispositivos"], ["favorites", "Favoritos"],
    ...store.rooms.map((r) => [`room:${r.id}`, `Ambiente: ${r.name}`]),
    ...store.groups.map((g) => [`group:${g.id}`, `Grupo: ${g.name}`]), ["devices", "Dispositivos específicos…"]];
  const cur = target.type === "room" || target.type === "group" ? `${target.type}:${target.id}` : target.type;
  const el = html(`<div><select class="input">${opts.map(([v, l]) => `<option value="${v}" ${v === cur ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>
    <div class="check-list hidden" style="margin-top:8px">${devicesSorted().map((d) => `<label class="check-row"><input type="checkbox" value="${esc(d.id)}" ${(target.ids || []).includes(d.id) ? "checked" : ""}><span>${esc(d.name)}</span><span class="s">${esc(d.model)}</span></label>`).join("")}</div></div>`);
  const sel = $("select", el), list = $(".check-list", el);
  const sync = () => list.classList.toggle("hidden", sel.value !== "devices");
  sel.addEventListener("change", sync);
  sync();
  el.value = () => {
    const v = sel.value;
    if (v.startsWith("room:")) return { type: "room", id: Number(v.slice(5)) };
    if (v.startsWith("group:")) return { type: "group", id: Number(v.slice(6)) };
    if (v === "devices") return { type: "devices", ids: $$("input:checked", list).map((i) => i.value) };
    return { type: v };
  };
  return el;
}

/** Editor de estado (usado em cenas e automações). */
export function stateEditor(entry = { power: true, brightness: 80, color_temp: 3000 }, { allowEffect = true, allowOff = true } = {}) {
  const mode = entry.effect ? "effect" : entry.power === false ? "off" : entry.rgb ? "color" : entry.color_temp ? "white" : "bright";
  const effects = store.effects;
  const el = html(`<div>
    <div class="field"><label>Ação</label><select class="input" data-k="mode">
      <option value="white">Ligar — luz branca</option><option value="color">Ligar — cor</option>
      <option value="bright">Ligar — somente intensidade</option>
      ${allowOff ? '<option value="off">Desligar</option>' : ""}
      ${allowEffect ? '<option value="effect">Efeito de luz</option>' : ""}</select></div>
    <div class="row-fields">
      <div class="field" data-show="white color bright effect"><label>Intensidade: <b data-o="b"></b></label><input type="range" min="1" max="100" data-k="brightness" value="${entry.brightness || 80}"></div>
      <div class="field" data-show="white"><label>Temperatura: <b data-o="ct"></b></label><input type="range" min="1700" max="6500" step="50" data-k="ct" value="${entry.color_temp || 3000}"></div>
      <div class="field" data-show="color"><label>Cor</label><input type="color" class="input" style="padding:4px;height:42px" data-k="rgb" value="${esc(entry.rgb || "#ff8a3d")}"></div>
      <div class="field" data-show="effect"><label>Efeito</label><select class="input" data-k="effect">${effects.map((e) => `<option value="${e.id}" ${e.id === entry.effect ? "selected" : ""}>${esc(e.name)}</option>`).join("")}</select></div>
      <div class="field" data-show="effect"><label>Duração (efeitos graduais, minutos)</label><input class="input" type="number" min="1" max="240" data-k="dur" value="${Math.round((entry.duration_s || 900) / 60)}"></div>
    </div></div>`);
  const q = (k) => $(`[data-k="${k}"]`, el);
  q("mode").value = mode;
  const sync = () => {
    const m = q("mode").value;
    $$("[data-show]", el).forEach((f) => f.classList.toggle("hidden", !f.dataset.show.split(" ").includes(m)));
    $('[data-o="b"]', el).textContent = `${q("brightness").value}%`;
    $('[data-o="ct"]', el).textContent = `${q("ct").value} K`;
    q("ct").style.accentColor = kelvinToHex(Number(q("ct").value));
  };
  el.addEventListener("input", sync);
  sync();
  el.value = () => {
    const m = q("mode").value;
    const b = Number(q("brightness").value);
    if (m === "off") return { power: false };
    if (m === "effect") {
      const e = { effect: q("effect").value, brightness: b };
      const info = effects.find((x) => x.id === e.effect);
      if (info?.timed) e.duration_s = Math.max(1, Number(q("dur").value || 15)) * 60;
      return e;
    }
    if (m === "white") return { power: true, brightness: b, color_temp: Number(q("ct").value) };
    if (m === "color") return { power: true, brightness: b, rgb: q("rgb").value };
    return { power: true, brightness: b };
  };
  return el;
}

export function describeState(e) {
  if (!e) return "—";
  if (e.effect) return store.effects.find((x) => x.id === e.effect)?.name || e.effect;
  if (e.power === false) return "Desligar";
  const parts = [];
  if (e.brightness) parts.push(`${e.brightness}%`);
  if (e.color_temp) parts.push(`${e.color_temp} K`);
  if (e.rgb) parts.push(e.rgb.toUpperCase());
  return parts.join(" · ") || "Ligar";
}
