# Histórico de versões

O formato segue [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e o projeto usa [versionamento semântico](https://semver.org/lang/pt-BR/).

## [1.0.1] — 2026-12-08

### Corrigido
- O servidor não iniciava quando aberto pelo aplicativo de bandeja: o `LumiControl.exe` e o `iniciar.bat` falhavam com o erro `'charmap' codec can't encode character '\u2192'`.
  - Causa: sem janela de console, o Windows usa a codificação cp1252, que não tem o caractere "→" da mensagem inicial.
  - Correção: toda a saída de texto agora usa UTF-8, e caracteres impossíveis de exibir nunca interrompem o programa.
- Novo teste automatizado reproduz o cenário. O teste do executável na release agora inicia o servidor do mesmo modo que a bandeja.

## [1.0.0] — 2026-12-06

Primeira versão.

### Adicionado
- **Protocolo Yeelight LAN Control.**
  - Descoberta multicast/unicast na porta UDP 1982 e escuta de anúncios.
  - Conexão TCP persistente, com associação de respostas por `id` e notificações `props`.
  - Comandos `set_power`, `toggle`, `set_bright`, `set_rgb`, `set_hsv`, `set_ct_abx`, `get_prop`, `set_scene`, `start_cf`, `stop_cf`, `set_default` e `set_name`.
- **Conexão e identificação.**
  - O ID do dispositivo é a referência permanente.
  - Detecta mudança de IP (DHCP) sem criar duplicatas.
  - Reconexão automática com espera progressiva.
  - Detecção de dispositivos offline e adição manual por IP.
  - Escolha da interface de rede.
- **Fila e confiabilidade.** Fila por dispositivo com coalescência de ajustes, limitador de taxa (55 comandos/min), tempos limite e confirmação real antes de exibir o estado.
- **Organização.** Ambientes, grupos e favoritos. Comandos coletivos em paralelo, com relatório de falhas por dispositivo.
- **Efeitos:** vela, respirar, festa, arco-íris, romance, oceano, alerta, nascer do sol, pôr do sol e desligamento gradual.
- **Cenas.**
  - Cenas prontas: Cinema, Relaxamento, Leitura, Trabalho, Iluminação noturna, Festa, Boa noite e Bom dia.
  - Criar, editar, duplicar e excluir.
  - Salvar o estado atual.
- **Automações.** Gatilhos por horário com dias da semana ou data única. Sequências de ações com espera, rampas de brilho e pausa temporária. Fuso `America/Sao_Paulo` por padrão.
- **Interface web responsiva.**
  - Temas claro e escuro, roda de cores, faixa de temperatura de cor e cores favoritas.
  - Navegação inferior no celular e PWA.
  - Estado em tempo real via WebSocket.
- **Diagnóstico.** Interfaces, UDP, multicast, porta 1982, TCP por dispositivo, latência, orientações e logs exportáveis.
- **Segurança.**
  - Escuta só em `127.0.0.1` por padrão. O acesso pela rede é opcional e exige senha (scrypt).
  - Sessões com hash e limite de login.
  - Validação de Host e Origin, e CSP.
  - Ações administrativas apenas no próprio computador.
- **Windows.**
  - Scripts `instalar.bat`, `iniciar.bat`, `parar.bat` e `atualizar.bat`.
  - Aplicativo de bandeja e início automático.
  - Regra de firewall opcional (somente redes privadas).
  - Executável gerado com PyInstaller.
- **Atualização assistida** a partir das releases do GitHub, com backup completo, preservação de dados e reversão.
- **Simulador do protocolo**, com dispositivos claramente marcados como SIMULADO.
- **Documentação:** demonstração estática no GitHub Pages, documentação da API e roteiro de validação com hardware.
- **Testes automatizados** com o simulador (pytest) e CI no GitHub Actions (Windows e Linux).

### Limitações conhecidas
- Ainda não validado com lâmpadas físicas (veja `docs/validacao-hardware.md`).
- Luz de fundo (`bg_*`), modo música e temporizadores internos (`cron_*`) não são suportados.

[1.0.1]: https://github.com/BrunoAlmeida87/Yeelight/releases/tag/v1.0.1
[1.0.0]: https://github.com/BrunoAlmeida87/Yeelight/releases/tag/v1.0.0
