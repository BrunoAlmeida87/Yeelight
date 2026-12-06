# API do LumiControl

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


### auth

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/auth/status` | Situação da autenticação |
| `POST` | `/api/auth/login` | Entrar (cria sessão) |
| `POST` | `/api/auth/logout` | Sair |
| `POST` | `/api/auth/password` | Define/altera a senha de acesso pela rede |
| `POST` | `/api/auth/revoke-all` | Encerra todas as sessões |

### automations

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/automations` | Lista automações |
| `POST` | `/api/automations` | Cria automação |
| `PUT` | `/api/automations/{automation_id}` | Altera automação |
| `DELETE` | `/api/automations/{automation_id}` | Exclui automação |
| `POST` | `/api/automations/{automation_id}/enabled` | Ativa ou desativa |
| `POST` | `/api/automations/{automation_id}/pause` | Pausa por N horas (`hours: null` retoma) |
| `POST` | `/api/automations/{automation_id}/run` | Executa agora |

### bootstrap

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/bootstrap` | Estado inicial completo para a interface |

### command

| Método | Rota | Descrição |
|---|---|---|
| `POST` | `/api/command` | Comando coletivo (todos, ambiente, grupo, favoritos, lista) |

### devices

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/devices` | Lista dispositivos |
| `GET` | `/api/devices/{device_id}` | Detalhes de um dispositivo |
| `PATCH` | `/api/devices/{device_id}` | Renomeia, define ambiente ou favorito |
| `DELETE` | `/api/devices/{device_id}` | Esquece um dispositivo |
| `POST` | `/api/devices/reorder` | Reordena dispositivos |
| `POST` | `/api/devices/{device_id}/command` | Envia comando de luz (aguarda confirmação) |
| `POST` | `/api/devices/{device_id}/effect` | Inicia ou para um efeito |
| `POST` | `/api/devices/{device_id}/refresh` | Relê o estado da lâmpada |
| `POST` | `/api/devices/{device_id}/default` | Salva o estado atual como padrão na lâmpada |
| `POST` | `/api/devices/{device_id}/reconnect` | Força reconexão |
| `POST` | `/api/devices/{device_id}/diagnose` | Teste de TCP e resposta da lâmpada |
| `POST` | `/api/devices/manual` | Adiciona dispositivo por IP (somente IP local) |

### diagnostics

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/diagnostics` | Diagnóstico completo |
| `GET` | `/api/diagnostics/help` | Orientações de Controle LAN e rede |

### discover

| Método | Rota | Descrição |
|---|---|---|
| `POST` | `/api/discover` | Busca dispositivos na rede |

### effect

| Método | Rota | Descrição |
|---|---|---|
| `POST` | `/api/effect` | Efeito coletivo |

### effects

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/effects` | Efeitos disponíveis |

### groups

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/groups` | Lista grupos |
| `POST` | `/api/groups` | Cria grupo |
| `PUT` | `/api/groups/{group_id}` | Altera grupo |
| `DELETE` | `/api/groups/{group_id}` | Exclui grupo |
| `POST` | `/api/groups/reorder` | Reordena grupos |

### health

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/health` | Situação do servidor e versão |

### logs

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/logs` | Logs recentes (filtro por nível) |
| `GET` | `/api/logs/export` | Exporta logs em texto |

### network

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/network` | Interfaces e situação da rede |

### rooms

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/rooms` | Lista ambientes |
| `POST` | `/api/rooms` | Cria ambiente |
| `PUT` | `/api/rooms/{room_id}` | Altera ambiente |
| `DELETE` | `/api/rooms/{room_id}` | Exclui ambiente |
| `POST` | `/api/rooms/reorder` | Reordena ambientes |

### scenes

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/scenes` | Lista cenas |
| `POST` | `/api/scenes` | Cria cena |
| `PUT` | `/api/scenes/{scene_id}` | Altera cena |
| `DELETE` | `/api/scenes/{scene_id}` | Exclui cena |
| `POST` | `/api/scenes/{scene_id}/duplicate` | Duplica cena |
| `POST` | `/api/scenes/{scene_id}/apply` | Aplica cena |
| `POST` | `/api/scenes/reorder` | Reordena cenas |
| `POST` | `/api/scenes/capture` | Salva o estado atual como cena |

### settings

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/settings` | Preferências |
| `PATCH` | `/api/settings` | Altera preferências |

### summary

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/summary` | Resumo (total, online, offline, ligadas) |

### system

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/system` | Informações do sistema |
| `POST` | `/api/system/lan` 🔒 | Libera/bloqueia o acesso pela rede local |
| `POST` | `/api/system/autostart` 🔒 | Início automático com o Windows |
| `POST` | `/api/system/restart` 🔒 | Reinicia o servidor |
| `POST` | `/api/system/shutdown` 🔒 | Encerra o servidor |
| `GET` | `/api/system/update/check` | Verifica nova versão |
| `POST` | `/api/system/update/apply` 🔒 | Baixa e instala a nova versão (com backup) |
| `GET` | `/api/system/backups` | Lista backups |
| `POST` | `/api/system/backup` | Cria backup do banco |
| `POST` | `/api/system/rollback` 🔒 | Restaura a versão anterior |
