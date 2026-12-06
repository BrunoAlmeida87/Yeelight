"""Gera docs/api.md a partir do esquema OpenAPI da aplicação.

Uso: python scripts/gen_api_docs.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LUMICONTROL_NO_UPDATE_CHECK", "1")

from lumicontrol.app import create_app  # noqa: E402
from lumicontrol.config import load_config  # noqa: E402

HEADER = """# API do LumiControl

Documentação interativa, com esquemas completos e opção de testar cada rota: `http://localhost:8765/api/docs` (Swagger); esquema em `/api/openapi.json`. Este arquivo é gerado por `scripts/gen_api_docs.py`.

## Autenticação

- Requisições do **próprio computador** (`127.0.0.1`/`::1`) são confiáveis e não precisam de login.
- Requisições pela **rede local** (só quando o acesso foi liberado) exigem sessão:
  - `POST /api/auth/login` com `{"password": "..."}` devolve um cookie `HttpOnly`;
  - clientes que não guardam cookies podem enviar o mesmo token de sessão no cabeçalho `Authorization: Bearer <token>`.
- Requisições que alteram dados precisam ter `Origin` igual ao do servidor (proteção contra CSRF), e o `Host` precisa ser
  um nome ou IP local conhecido (proteção contra DNS rebinding).
- Rotas marcadas com 🔒 só podem ser usadas a partir do próprio computador.

## Comandos de luz (`LightCommand`)

```json
{"power": true, "brightness": 60, "color_temp": 2700, "transition_ms": 400}
{"rgb": "#ff8800"}
{"hue": 200, "saturation": 80}
{"toggle": true}
```

- `brightness` vai de 1 a 100, `color_temp` de 1000 a 10000 K (limitada à faixa do modelo) e `transition_ms` de 0 a 600000.
- `hue` (0–359) e `saturation` (0–100) devem ser enviados juntos.
- A resposta só chega depois da confirmação da lâmpada:
  - sucesso: `{"id": "...", "ok": true, "state": {...}, "elapsed_ms": 85}`;
  - falha: `{"id": "...", "ok": false, "error": "...", "kind": "timeout|offline|unsupported|error"}`.

Alvos coletivos (`POST /api/command`, `POST /api/effect`):
`{"target": {"type": "all|room|group|favorites|devices", "id": 1, "ids": ["yeelight:0x…"]}, "command": {...}}`.
A resposta traz `ok`, `succeeded`, `failed` e `results`, com um item por dispositivo.

## WebSocket `/ws`

Ao conectar, o servidor envia `{"type": "hello", ...}`. Depois, envia eventos `{"type": ..., "data": ..., "summary"?: ...}`:

| Evento | Quando |
|---|---|
| `device_state` | O estado de uma lâmpada mudou (comando, app oficial, interruptor, efeito) |
| `device_added`, `device_updated`, `device_removed` | Dispositivo descoberto, alterado (nome, IP, status) ou removido |
| `command_result` | Resultado de cada comando |
| `rooms`, `groups`, `scenes`, `automations`, `settings` | A lista correspondente mudou (envia a lista completa) |
| `scene_applied`, `automation_run` | Cena aplicada ou automação executada (com contagem de falhas) |
| `update_available` | Nova versão encontrada |

Envie `ping` (texto) para manter a conexão; o servidor responde `{"type": "pong"}`.

## Rotas
"""

PT = {
    "health": "Situação do servidor e versão", "auth_status": "Situação da autenticação",
    "login": "Entrar (cria sessão)", "logout": "Sair", "set_password": "Define/altera a senha de acesso pela rede",
    "revoke_all": "Encerra todas as sessões", "bootstrap": "Estado inicial completo para a interface",
    "summary": "Resumo (total, online, offline, ligadas)", "list_devices": "Lista dispositivos",
    "get_device": "Detalhes de um dispositivo", "update_device": "Renomeia, define ambiente ou favorito",
    "delete_device": "Esquece um dispositivo", "reorder_devices": "Reordena dispositivos",
    "device_command": "Envia comando de luz (aguarda confirmação)", "device_effect": "Inicia ou para um efeito",
    "device_refresh": "Relê o estado da lâmpada", "device_default": "Salva o estado atual como padrão na lâmpada",
    "device_reconnect": "Força reconexão", "device_diagnose": "Teste de TCP e resposta da lâmpada",
    "discover": "Busca dispositivos na rede", "add_manual": "Adiciona dispositivo por IP (somente IP local)",
    "target_command": "Comando coletivo (todos, ambiente, grupo, favoritos, lista)", "target_effect": "Efeito coletivo",
    "effects": "Efeitos disponíveis", "list_rooms": "Lista ambientes", "create_room": "Cria ambiente",
    "update_room": "Altera ambiente", "delete_room": "Exclui ambiente", "reorder_rooms": "Reordena ambientes",
    "list_groups": "Lista grupos", "create_group": "Cria grupo", "update_group": "Altera grupo",
    "delete_group": "Exclui grupo", "reorder_groups": "Reordena grupos", "list_scenes": "Lista cenas",
    "create_scene": "Cria cena", "update_scene": "Altera cena", "delete_scene": "Exclui cena",
    "duplicate_scene": "Duplica cena", "apply_scene": "Aplica cena", "reorder_scenes": "Reordena cenas",
    "capture_scene": "Salva o estado atual como cena", "list_automations": "Lista automações",
    "create_automation": "Cria automação", "update_automation": "Altera automação",
    "delete_automation": "Exclui automação", "set_automation_enabled": "Ativa ou desativa",
    "pause_automation": "Pausa por N horas (`hours: null` retoma)", "run_automation": "Executa agora",
    "get_settings": "Preferências", "patch_settings": "Altera preferências", "network": "Interfaces e situação da rede",
    "diagnostics": "Diagnóstico completo", "diagnostics_help": "Orientações de Controle LAN e rede",
    "logs": "Logs recentes (filtro por nível)", "export_logs": "Exporta logs em texto", "system": "Informações do sistema",
    "set_lan": "Libera/bloqueia o acesso pela rede local", "set_autostart": "Início automático com o Windows",
    "restart": "Reinicia o servidor", "shutdown": "Encerra o servidor", "update_check": "Verifica nova versão",
    "update_apply": "Baixa e instala a nova versão (com backup)", "backups": "Lista backups",
    "create_backup": "Cria backup do banco", "rollback": "Restaura a versão anterior",
}

LOCAL_ONLY = {"/api/system/lan", "/api/system/autostart", "/api/system/restart", "/api/system/shutdown",
              "/api/system/update/apply", "/api/system/rollback"}


def main() -> None:
    tmp = tempfile.mkdtemp()
    app = create_app(load_config(Path(tmp) / "none.toml", data_dir=Path(tmp)))
    spec = app.openapi()
    groups: dict[str, list[str]] = {}
    for path, ops in spec["paths"].items():
        section = path.split("/")[2] if path.count("/") >= 2 else "geral"
        for method, op in ops.items():
            name = op.get("operationId", "").split("_api_")[0]
            summary = PT.get(name) or (op.get("description") or op.get("summary") or "").strip().splitlines()[0]
            lock = " 🔒" if path in LOCAL_ONLY and method == "post" else ""
            groups.setdefault(section, []).append(f"| `{method.upper()}` | `{path}`{lock} | {summary} |")
    out = [HEADER]
    for section in sorted(groups):
        out.append(f"\n### {section}\n\n| Método | Rota | Descrição |\n|---|---|---|")
        out.extend(groups[section])
    (ROOT / "docs" / "api.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("docs/api.md atualizado")


if __name__ == "__main__":
    main()
