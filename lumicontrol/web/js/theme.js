// Tema claro/escuro (automático segue o sistema)
const media = window.matchMedia("(prefers-color-scheme: light)");
let current = "auto";

export function applyTheme(mode) {
  current = mode || "auto";
  const light = current === "light" || (current === "auto" && media.matches);
  document.documentElement.dataset.theme = light ? "light" : "dark";
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = light ? "#f3f2ee" : "#0e0f13";
}

media.addEventListener?.("change", () => current === "auto" && applyTheme("auto"));
applyTheme(localStorage.getItem("lumi.theme") || "auto");
