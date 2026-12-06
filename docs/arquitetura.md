# Arquitetura

```
 Navegador (desktop/celular)          Servidor LumiControl (Python, asyncio)                 Rede local
┌──────────────────────────┐   HTTP   ┌───────────────────────────────────────────┐
│ Interface web (ES modules)│ ───────▶ │ FastAPI  ── SecurityMiddleware            │
│  store.js  ◀── WebSocket ─┼──────────│   │  (Host, Origin, sessão, CSP)          │
└──────────────────────────┘           │   ▼                                       │
                                       │ API REST /api/*      WebSocket /ws        │
                                       │   │                     ▲                 │
                                       │   ▼                     │ EventBus        │
                                       │ Hub ── AutomationEngine ┘                 │
                                       │   │  (dispositivos, alvos, cenas, rampas) │
                                       │   ▼                                       │
                                       │ Adaptadores ─ YeelightAdapter ────────────┼──▶ UDP 1982 (multicast/unicast)
                                       │               ├ YeelightHandler (1/lâmpada)┼──▶ TCP 55443 (JSON por linha)
                                       │               └ AdvertisementListener ◀───┼─── anúncios NOTIFY
                                       │ SQLite (data/lumicontrol.db)              │
                                       └───────────────────────────────────────────┘
```

## Componentes

| Módulo | Responsabilidade |
|---|---|
| `adapters/yeelight/protocol.py` | Formatos do protocolo: mensagem de busca, parsing dos cabeçalhos de descoberta, codificação de comandos, mapeamento de propriedades para estado normalizado, codificação de fluxos de cor (`start_cf`). Funções puras, sem rede. |
| `adapters/yeelight/connection.py` | Conexão TCP persistente com uma lâmpada. Associa respostas por `id`, despacha notificações `props`, aplica tempo limite e limitador de taxa (janela deslizante, padrão 55 cmd/min). |
| `adapters/yeelight/discovery.py` | Busca `M-SEARCH` (multicast e unicast) a partir de cada interface. Inclui o escutador de anúncios na porta 1982 com adesão ao grupo multicast. |
| `adapters/yeelight/adapter.py` | Um `YeelightHandler` por lâmpada. Tem supervisor de conexão com espera exponencial (1 s a 120 s), consulta periódica quando não há notificações e fila de operações com **coalescência**: ajustes rápidos do mesmo tipo substituem os pendentes. `build_calls` traduz um comando genérico para os métodos do protocolo suportados pelo modelo. |
| `core/hub.py` | Registro central de dispositivos (chave = ID permanente, não o IP). Faz upsert com detecção de mudança de IP e de duplicatas, resolve alvos (todos, ambiente, grupo, favoritos, lista), executa comandos coletivos em paralelo, cenas, efeitos e rampas, e publica eventos. |
| `core/automations.py` | Agendador persistente: gatilhos de horário semanal e únicos, ações em sequência, pausa temporária e fuso horário configurável. |
| `core/effects.py` | Efeitos de luz convertidos em fluxos `start_cf`. Os longos (nascer e pôr do sol) são divididos em etapas. |
| `core/events.py` | Barramento de eventos assíncrono. As filas descartam os eventos mais antigos se um cliente estiver lento. |
| `api/routes.py`, `api/ws.py` | API REST e canal WebSocket. |
| `security.py` | Hash de senha (scrypt), sessões, limite de login, validação de Host/Origin e cabeçalhos de segurança. |
| `db.py` | SQLite com migrações versionadas (`PRAGMA user_version`), WAL e backups pela API de backup do SQLite. |
| `updater.py` | Verificação de releases no GitHub, backup completo, instalação com proteção contra *zip slip*, reversão. |
| `simulator/` | Lâmpadas virtuais com o protocolo real, usadas nos testes e no modo de simulação. |
| `tray.py`, `winutil.py` | Aplicativo de bandeja e início automático no Windows. |

## Fluxo de um comando

1. A interface envia `POST /api/devices/{id}/command` com, por exemplo, `{"brightness": 40, "transition_ms": 400}` e marca o dispositivo como **pendente**.
2. O `Hub` valida o comando e encaminha para o adaptador do dispositivo.
3. O `YeelightHandler` coloca a operação na fila. Se já houver um ajuste de brilho aguardando, ele é **substituído**.
4. O worker aguarda o limitador de taxa, envia `{"id":N,"method":"set_bright","params":[40,"smooth",400]}\r\n` e espera `{"id":N,"result":["ok"]}`.
5. Só após a resposta `ok` o estado é atualizado e a resposta HTTP volta com `ok: true`. Em erro ou tempo limite, volta `ok: false` com o motivo. A interface nunca mostra sucesso antes disso.
6. A lâmpada também envia `{"method":"props","params":{"bright":"40"}}`. Esse evento atualiza todos os clientes via WebSocket, inclusive mudanças feitas pelo app oficial ou pelo interruptor.

## Estados de um dispositivo

`online` · `offline` · `connecting`. Na interface, eles se combinam com `pending` (comando em andamento) e `error` (último comando falhou) para exibir: ligado, desligado, offline, conectando, aguardando confirmação e erro.

## Adaptadores para outros fabricantes

Novos fabricantes implementam `core/adapter.py::DeviceAdapter` e são registrados em `adapters/registry.py`:

```python
class DeviceAdapter(ABC):
    name: str                      # ex.: "hue"
    async def start(self) -> None  # descoberta inicial, conexões
    async def stop(self) -> None
    async def discover(self, timeout: float) -> dict
    async def add_manual(self, host: str, port: int | None) -> Device
    async def apply(self, device, cmd: LightCommand) -> None   # lança CommandError
    async def run_flow(self, device, flow) -> None
    async def stop_flow(self, device) -> None
    async def refresh(self, device) -> None
    async def set_name(self, device, name: str) -> None
    async def set_default(self, device) -> None
    async def connect(self, device) -> None
    async def forget(self, device) -> None
    async def diagnose(self, device) -> dict
    def status(self) -> dict
```

Os dispositivos usam IDs com prefixo do adaptador (`yeelight:0x…`, `hue:…`). O `Hub` informa as capacidades (`power`, `brightness`, `color_temp`, `rgb`, `hsv`, `flow`…), e a interface se adapta a elas. Adaptadores planejados, ainda **não implementados**: BroadLink, Xiaomi/Mi Home, Philips Hue, Tuya, Matter, Home Assistant, MQTT, Samsung TV e TRMNL/E-ink.

## Decisões

- **Sem etapa de build no front-end:** os módulos ES são servidos diretamente. Isso mantém a instalação leve e sem Node.js.
- **Um processo, baixo consumo:** um único servidor asyncio. Cada lâmpada usa uma conexão TCP, e a consulta periódica é feita só quando não chegam notificações.
- **Confirmação real:** o estado exibido vem da resposta ou da notificação da lâmpada, nunca do comando enviado.
- **Segurança por padrão:** escuta apenas em `127.0.0.1`. O acesso pela rede exige ação explícita e senha.
