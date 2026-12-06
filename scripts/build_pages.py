"""Gera a demonstração estática (GitHub Pages) em ``site/``.

A interface é a mesma do aplicativo; ``window.LUMI_DEMO = true`` faz com que todas as chamadas
de API sejam atendidas pelo backend simulado em ``js/demo.js`` (dispositivos fictícios, sem rede).

Uso: python scripts/build_pages.py [destino]
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "lumicontrol" / "web"
MARKER = '<script type="module" src="js/app.js"></script>'
INJECT = '<script>window.LUMI_DEMO = true;</script>\n  '


def build(dest: Path) -> Path:
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(WEB, dest, ignore=shutil.ignore_patterns("sw.js"))
    index = dest / "index.html"
    html = index.read_text(encoding="utf-8")
    if MARKER not in html:
        raise SystemExit("index.html sem o marcador do script principal")
    html = html.replace(MARKER, INJECT + MARKER)
    html = html.replace("<title>LumiControl</title>", "<title>LumiControl — demonstração (simulada)</title>")
    index.write_text(html, encoding="utf-8")
    (dest / ".nojekyll").write_text("", encoding="utf-8")
    return dest


if __name__ == "__main__":
    out = build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "site")
    print(f"Demonstração gerada em {out}")
