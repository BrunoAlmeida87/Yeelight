<p align="center"><img src="lumicontrol/web/assets/logo.svg" width="88" alt="LumiControl"></p>

<h1 align="center">LumiControl</h1>

<p align="center">
Controle <b>local</b> de iluminação Yeelight pelo protocolo oficial <i>LAN Control</i>.<br>
Sem nuvem, sem contas, sem APIs pagas. Funciona mesmo sem internet.
</p>

<p align="center">
<a href="https://github.com/BrunoAlmeida87/Yeelight/actions/workflows/tests.yml"><img src="https://github.com/BrunoAlmeida87/Yeelight/actions/workflows/tests.yml/badge.svg" alt="Testes"></a>
<a href="https://github.com/BrunoAlmeida87/Yeelight/releases"><img src="https://img.shields.io/github/v/release/BrunoAlmeida87/Yeelight?include_prereleases&label=vers%C3%A3o" alt="Versão"></a>
<img src="https://img.shields.io/badge/python-3.11%2B-3776ab" alt="Python 3.11+">
<img src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078d4" alt="Windows 10/11">
</p>

<p align="center">
<img src="docs/img/painel.png" width="760" alt="Painel do LumiControl">
</p>

> **Demonstração online:** <https://brunoalmeida87.github.io/Yeelight/>.
> A demonstração roda inteiramente no navegador, com dispositivos **simulados**. Ela não controla nenhuma lâmpada.
> Para controlar lâmpadas reais, instale o LumiControl em um computador da mesma rede Wi-Fi.

---

## Sumário

- [Recursos](#recursos)
- [Requisitos](#requisitos)
- [Instalação](#instalação)
- [Uso no dia a dia](#uso-no-dia-a-dia)
- [Acesso pelo celular](#acesso-pelo-celular)
- [Ativando o Controle LAN nas lâmpadas](#ativando-o-controle-lan-nas-lâmpadas)
- [Cenas e automações](#cenas-e-automações)
- [Diagnóstico](#diagnóstico)
- [Segurança](#segurança)
- [Atualização, backup e restauração](#atualização-backup-e-restauração)
- [Modo de simulação](#modo-de-simulação)
- [Validação com lâmpadas reais](#validação-com-lâmpadas-reais)
- [Limitações conhecidas](#limitações-conhecidas)
- [Desenvolvimento](#desenvolvimento)
- [Licença](#licença)

## Recursos

**Descoberta e conexão**
- Encontra as lâmpadas automaticamente pela busca multicast `239.255.255.250:1982`. Também escuta os anúncios que as lâmpadas enviam ao ligar.
- Novas lâmpadas aparecem sem reiniciar nada. Há também busca manual e inclusão por IP.
- O identificador permanente é o **ID do dispositivo**, não o IP. Quando o roteador muda o IP via DHCP, o LumiControl reconhece a mesma lâmpada, atualiza o endereço e não cria duplicatas.
- Reconecta sozinho quando a lâmpada volta, com espera progressiva entre as tentativas.
- Permite escolher a interface de rede quando o computador tem mais de uma (Wi-Fi, cabo, VPN).

**Controle**
- Liga e desliga, ajusta brilho e escolhe a temperatura de cor com uma faixa do quente ao frio e predefinições.
- Para modelos coloridos, há roda de cores (RGB/HSV) e cores favoritas.
- A interface mostra **somente os controles que cada modelo suporta**, com base nas capacidades que a própria lâmpada informa.
- Efeitos de luz: vela, respirar, festa, arco-íris, romance, oceano, alerta, nascer do sol, pôr do sol e desligamento gradual.
- Comandos suportados: `set_power`, `toggle`, `set_bright`, `set_rgb`, `set_hsv`, `set_ct_abx`, `get_prop`, `set_scene`, `start_cf`, `stop_cf`, `set_default` e `set_name`.
- Os comandos de cada lâmpada vão para uma fila. Isso respeita o limite de comandos por minuto do firmware, e os sliders têm debounce para não sobrecarregar a lâmpada.
- Cada comando tem tempo limite, e a confirmação vem da resposta da própria lâmpada.

**Organização**
- Ambientes (cômodos), grupos e favoritos.
- Controle de todas as luzes de uma vez.
- Comandos coletivos são executados em paralelo, com relatório de falha por dispositivo.

**Cenas**
- Já vêm prontas: Cinema, Relaxamento, Leitura, Trabalho, Iluminação noturna, Festa, Boa noite e Bom dia.
- É possível criar, editar, duplicar e excluir cenas, e salvar o estado atual das luzes como uma cena.

**Automações**
- Gatilhos: horários com dias da semana, ou uma data e hora únicas (temporizador).
- Ações: ligar e desligar, aplicar estado, aplicar cena, efeito, mudança gradual de brilho e espera entre ações (sequências).
- Simulações de nascer e pôr do sol, desligamento gradual e pausa temporária.
- O fuso horário padrão é `America/Sao_Paulo`.

**Interface**
- Interface web moderna com temas claro e escuro.
- No celular, é responsiva, com navegação inferior, e pode ser instalada como aplicativo (PWA).
- Mostra o estado em tempo real via WebSocket e as notificações das lâmpadas.
- Distingue *ligado*, *desligado*, *offline*, *conectando*, *aguardando confirmação* e *erro*. A interface **nunca** mostra uma ação como concluída antes de a lâmpada responder.

**Windows**
- Instalador, aplicativo na bandeja do sistema e início automático opcional.
- Executável sem dependência de Python.
- Atualização assistida com backup e reversão.

<p align="center">
<img src="docs/img/celular.png" width="260" alt="Tela inicial no celular">&nbsp;&nbsp;
<img src="docs/img/celular-cor.png" width="260" alt="Controle de cor no celular">
</p>

## Requisitos

- Windows 10 ou 11. O código também roda em Linux e macOS, mas os scripts `.bat` e o aplicativo de bandeja foram feitos para Windows.
- **Python 3.11 ou superior**, exceto se você usar o executável. O `instalar.bat` oferece instalar o Python via `winget`.
- O computador e as lâmpadas precisam estar na **mesma rede local**, sem isolamento de clientes no Wi-Fi.
- O **Controle LAN** precisa estar ativo em cada lâmpada (veja [abaixo](#ativando-o-controle-lan-nas-lâmpadas)).

## Instalação

### Opção A — pacote com Python (recomendado)

1. Baixe o arquivo `LumiControl-<versão>.zip` na [página de releases](https://github.com/BrunoAlmeida87/Yeelight/releases) e extraia-o, por exemplo em `C:\LumiControl`.
   Também é possível clonar o repositório: `git clone https://github.com/BrunoAlmeida87/Yeelight.git`.
2. Dê dois cliques em **`instalar.bat`**. O instalador:
   - verifica se há Python 3.11+ e, se não houver, oferece instalar;
   - cria um ambiente virtual isolado (`.venv`) e instala as dependências;
   - cria o `config.toml` a partir do `config.example.toml`;
   - cria um atalho **LumiControl** na Área de Trabalho.
3. Abra pelo atalho ou por **`iniciar.bat`**. O navegador abre em <http://localhost:8765>.

### Opção B — executável

Baixe `LumiControl-<versão>-windows-exe.zip`, extraia e execute **`LumiControl.exe`**. Não é preciso instalar Python.
- O `LumiControl.exe` abre o aplicativo de bandeja.
- O `lumicontrol-cli.exe` aceita os comandos de linha de comando (`status`, `set-password`, `lan on`...).

Como o executável não tem assinatura digital, o Windows SmartScreen pode exibir um aviso. Clique em *Mais informações → Executar assim mesmo*.

### Scripts

| Script | Função |
|---|---|
| `instalar.bat` | Instala ou reinstala as dependências. Aceita `/quiet` (sem perguntas). |
| `iniciar.bat` | Inicia o LumiControl na bandeja do sistema. Se ele já estiver rodando, apenas abre a interface. Aceita `/silent` (sem abrir o navegador). |
| `parar.bat` | Encerra o servidor e o ícone da bandeja. |
| `atualizar.bat` | Atualiza para a versão mais recente, com backup prévio. Use `atualizar.bat /rollback` para voltar à versão anterior. |
| `scripts\firewall-permitir.bat` | *Opcional, requer administrador.* Libera o LumiControl no Firewall do Windows **somente em redes privadas**. |

### Linha de comando

```bash
.venv\Scripts\python -m lumicontrol run          # inicia o servidor (em primeiro plano)
.venv\Scripts\python -m lumicontrol status       # informa se está em execução e os endereços
.venv\Scripts\python -m lumicontrol stop         # encerra
.venv\Scripts\python -m lumicontrol set-password # define a senha de acesso pela rede
.venv\Scripts\python -m lumicontrol lan on       # libera o acesso pela rede local (lan off desativa)
.venv\Scripts\python -m lumicontrol autostart on # inicia com o Windows
.venv\Scripts\python -m lumicontrol --simulate   # inicia com dispositivos simulados
```

## Uso no dia a dia

- **Desktop:** abra <http://localhost:8765> ou use o ícone na bandeja (*Abrir LumiControl*).
- **Bandeja do sistema:** o ícone permite abrir a interface, ver o endereço para o celular e o resumo dos dispositivos, iniciar, parar e reiniciar o servidor, ativar o início com o Windows e sair.
- **Início automático:** ative em *Configurações → Sistema → Iniciar com o Windows*, ou pelo menu da bandeja. O LumiControl passa a iniciar sem janelas ao entrar no Windows.

> As automações só funcionam enquanto o LumiControl estiver em execução no computador.

## Acesso pelo celular

Por segurança, o servidor aceita conexões **somente do próprio computador** até que você libere o acesso pela rede:

1. No computador, abra *Configurações → Acesso pela rede local*, defina uma **senha** e ative a opção.
   Pela linha de comando, o equivalente é `set-password` seguido de `lan on`.
2. Reinicie o LumiControl quando a interface solicitar.
3. Na primeira conexão, o Windows pode perguntar se deseja permitir o acesso. Permita **apenas em redes privadas**.
   Também é possível usar `scripts\firewall-permitir.bat`.
4. No celular, conectado ao **mesmo Wi-Fi**, abra o endereço mostrado em *Configurações* ou no menu da bandeja (*Endereço para o celular*), por exemplo `http://<IP-do-computador>:8765`, e entre com a senha.

Dicas:
- Configure no roteador um **IP fixo (reserva DHCP)** para o computador, para que o endereço não mude.
- **Instalar como aplicativo (PWA):** no Android/Chrome use *Adicionar à tela inicial*; no iPhone/Safari use *Compartilhar → Adicionar à Tela de Início*.
  O modo aplicativo completo, com funcionamento offline da interface, exige HTTPS. Para isso, gere um certificado local com [mkcert](https://github.com/FiloSottile/mkcert) e informe os caminhos na seção `[tls]` do `config.toml`.
- **Nunca** configure redirecionamento de portas no roteador para o LumiControl. Ele foi feito para a rede doméstica. Para acesso remoto, prefira uma VPN, como WireGuard ou Tailscale.

## Ativando o Controle LAN nas lâmpadas

1. Abra o aplicativo oficial **Yeelight** (ou o Mi Home, conforme o modelo).
2. Toque na lâmpada → ícone de configurações (⚙) → **Controle LAN** (*LAN Control*) → ative.
3. Repita em cada lâmpada. Alguns modelos precisam ser desligados e religados depois de ativar.

Observações:
- Nem todos os modelos Yeelight suportam o protocolo local. Exemplos que não suportam: alguns modelos Bluetooth Mesh, algumas linhas Yeelight Pro/Matter e alguns modelos recentes.
- Redes de **convidados** e roteadores com **isolamento de clientes (AP isolation)** impedem a comunicação.
- O roteador precisa permitir **multicast** entre os dispositivos Wi-Fi. Em alguns roteadores, isso aparece como *IGMP snooping* ou *multicast enhancement*.
- Se a busca automática falhar mas você souber o IP da lâmpada, use *Dispositivos → Adicionar por IP*.

## Cenas e automações

- **Cenas** podem valer para todos os dispositivos, para um ambiente, para um grupo ou para dispositivos escolhidos.
  Uma cena pode definir um estado padrão (por exemplo, brilho 40% em 2700 K) e estados específicos por lâmpada.
  *Salvar estado atual* captura exatamente como as luzes estão.
  Em modelos sem suporte a cor ou a efeitos, a cena se adapta: aplica brilho e temperatura em vez da cor.
- **Automações** combinam um gatilho (horário recorrente ou data e hora únicas) com uma sequência de ações. Exemplos:
  - *Despertar suave*: nascer do sol de 15 min às 06:40 em dias úteis.
  - *Boa noite*: redução gradual até 1% em 10 min e depois desligar.
  - *Pausar*: suspende a automação por 1 h, 1 dia, 1 semana etc., e ela é retomada sozinha.
  - *Executar agora*: testa a automação imediatamente.
- Se o computador estiver desligado ou o servidor parado no horário, a execução é perdida. Automações atrasadas mais de 90 s não são executadas, para evitar acender luzes fora de hora.

## Diagnóstico

A tela **Diagnóstico** verifica:
- as interfaces de rede;
- se é possível usar UDP e enviar e receber multicast (busca real);
- se a porta 1982 está disponível para escutar anúncios;
- se cada lâmpada responde via TCP, e a latência;
- se as lâmpadas estão na mesma sub-rede;
- quais comandos cada modelo não suporta.

Ela também dá orientações para firewall, isolamento de Wi-Fi e Controle LAN. Os **logs técnicos** podem ser filtrados por nível e exportados em texto.

## Segurança

- **Apenas a rede local.** Por padrão, o servidor escuta somente em `127.0.0.1`. O acesso pela rede é opcional, exige senha e deve ser liberado pelo próprio computador.
- **Autenticação.**
  - As senhas são guardadas com *scrypt* e as sessões com tokens aleatórios, armazenados apenas como hash.
  - Há limite de tentativas de login.
  - O cookie de sessão é `HttpOnly` e `SameSite=Strict`.
- **Proteções web.**
  - O cabeçalho `Host` é validado, o que protege contra *DNS rebinding*.
  - O cabeçalho `Origin` é verificado, o que protege contra CSRF.
  - Há Content-Security-Policy restritiva e validação de todas as entradas.
- **Ações administrativas** (reiniciar, atualizar, restaurar, liberar a rede, início automático) só podem ser feitas a partir do próprio computador.
- **Nada é exposto à internet.** O LumiControl não abre portas no roteador (não usa UPnP), não envia telemetria e não depende de nuvem.
  O único acesso à internet é a verificação opcional de atualizações na API pública do GitHub, que pode ser desativada em `[updates]`.
- **O protocolo Yeelight não tem autenticação nem criptografia.** Qualquer dispositivo da mesma rede pode controlar as lâmpadas diretamente, e isso independe do LumiControl. Proteja a sua rede Wi-Fi com WPA2/WPA3 e, se possível, isole os dispositivos IoT em uma rede própria que continue acessível ao computador.
- O LumiControl **não altera** a configuração de rede, o firmware ou as credenciais das lâmpadas. Nomes e estados padrão (`set_name` e `set_default`) só são gravados na lâmpada quando você pede explicitamente.
- Dados locais ficam na pasta `data/`: banco, logs, backups e token de controle local. O `config.toml` também é local. Ambos estão no `.gitignore` e **não devem ser publicados**.

## Atualização, backup e restauração

- O LumiControl verifica se há versão nova nas releases do GitHub e mostra um aviso. **Nada é instalado sem a sua autorização.**
- *Configurações → Sistema → Atualizar*, ou o `atualizar.bat`:
  1. cria um **backup completo** (aplicação, `config.toml` e banco de dados) em `data/backups/`;
  2. baixa e instala a nova versão, preservando `data/` e `config.toml`;
  3. reinicia o servidor.
- **Reversão:** *Restaurar* na mesma tela, ou `atualizar.bat /rollback`, volta para a versão e o banco anteriores.
- O banco também recebe backup automático antes de qualquer migração de esquema. São mantidas as 15 cópias mais recentes.
- Em instalações via `git clone`, o `atualizar.bat` usa `git pull`. Na versão executável, baixe o novo `.zip` na página de releases.

## Modo de simulação

Para testar a interface sem lâmpadas, ou para desenvolvimento:

```bash
.venv\Scripts\python -m lumicontrol --simulate
```

- O LumiControl cria lâmpadas virtuais **neste computador**: colorida, teto, fita LED, branca, abajur e outra colorida. Elas falam o mesmo protocolo LAN Control, via TCP e UDP em `127.0.0.1`.
- Todas aparecem marcadas como **SIMULADO**.
- O simulador também pode rodar sozinho: `python -m lumicontrol.simulator --count 6`.
- Para manter a busca por lâmpadas reais junto com as simuladas, use `only = false` na seção `[simulation]` do `config.toml`.

## Validação com lâmpadas reais

Os testes automatizados usam o simulador do protocolo. **Até a versão 1.0.0, nenhum teste foi feito com lâmpadas Yeelight físicas.** Para validar na sua rede, siga o roteiro em [docs/validacao-hardware.md](docs/validacao-hardware.md). Ele cobre descoberta, comandos, troca de IP, offline e reconexão, cenas, automações e acesso pelo celular.

## Limitações conhecidas

- **Sem testes em hardware real até agora.** Veja a seção anterior.
- Recursos ainda não suportados:
  - luz de fundo (`bg_*`) de luminárias de teto com anel colorido;
  - modo música (`set_music`);
  - temporizadores internos da lâmpada (`cron_*`).
- O limite de cerca de 60 comandos por minuto por lâmpada é imposto pelo firmware. O LumiControl usa 55/min e agrupa ajustes rápidos de slider.
- Cada lâmpada aceita no máximo 4 conexões TCP simultâneas. O LumiControl usa 1, mas o app oficial e outras integrações também ocupam conexões.
- Gatilhos de nascer e pôr do sol são **efeitos de luz** em horários escolhidos por você. Não há cálculo astronômico do horário do sol.
- Para a interface funcionar offline no celular e o modo aplicativo ser completo, é preciso HTTPS (veja [Acesso pelo celular](#acesso-pelo-celular)).
- Os outros fabricantes listados na arquitetura (BroadLink, Hue, Tuya etc.) ainda não foram implementados.

## Desenvolvimento

```bash
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt   # no Windows: .venv\Scripts\pip
.venv/bin/python -m pytest                      # testes com o simulador
.venv/bin/ruff check lumicontrol tests          # lint
.venv/bin/python -m lumicontrol --simulate      # servidor com dispositivos simulados
```

- **API REST + WebSocket:** a documentação interativa fica em <http://localhost:8765/api/docs>, e o resumo em [docs/api.md](docs/api.md).
- **Arquitetura e adaptadores:** veja [docs/arquitetura.md](docs/arquitetura.md). Novos fabricantes entram como adaptadores em `lumicontrol/adapters/`.
- **Demonstração estática:** `python scripts/build_pages.py` gera `site/`, publicada pelo workflow do GitHub Pages.
- **Executável:** `pyinstaller packaging/lumicontrol.spec --noconfirm`, gerado automaticamente pelo workflow de release.
- **Release:** publique uma release com a tag `vX.Y.Z`, que deve ser igual à versão em `lumicontrol/__init__.py`. Pode ser pela interface do GitHub (*Releases → Draft a new release*) ou com `git push` da tag. O workflow testa o código, gera o `.zip` com o código e o `.zip` com o executável e os anexa à release. Executado manualmente sem tag, ele só gera os pacotes como artefatos.

Estrutura do projeto:

```
lumicontrol/
  adapters/yeelight/   protocolo, conexão TCP, descoberta UDP e adaptador
  core/                hub, modelos, efeitos, automações e eventos
  api/                 rotas REST e WebSocket
  simulator/           lâmpadas virtuais (protocolo real em localhost)
  web/                 interface (HTML/CSS/JS sem etapa de build)
  app.py, cli.py, tray.py, db.py, security.py, updater.py, diagnostics.py
tests/                 testes automatizados (pytest)
docs/                  documentação adicional
packaging/             especificação do executável (PyInstaller)
scripts/               utilitários (firewall, servidor, build da demonstração)
```

## Licença

[MIT](LICENSE). "Yeelight" é marca de seus respectivos proprietários. Este é um projeto independente, sem afiliação com a Yeelight ou a Xiaomi.
