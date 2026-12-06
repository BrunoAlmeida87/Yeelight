# Roteiro de validação com lâmpadas Yeelight reais

Os testes automatizados do LumiControl usam um **simulador** que fala o mesmo protocolo LAN Control: JSON por TCP na porta 55443 e descoberta UDP na porta 1982. O simulador cobre a lógica, mas **não substitui** o teste com lâmpadas físicas.

Até a versão 1.0.0, **nenhum teste com hardware real foi feito** pelos desenvolvedores. Siga este roteiro na sua rede e registre os resultados, se possível em uma *issue* do repositório, **sem incluir IPs, nomes de rede ou outros dados da sua casa**.

> Dica: deixe a tela **Diagnóstico → Logs técnicos** aberta no nível *Tudo* durante os testes. Se algo falhar, exporte o log e revise o conteúdo antes de compartilhar, removendo endereços e nomes.

## 0. Preparação

| # | Passo | Resultado esperado |
|---|---|---|
| 0.1 | Ative o **Controle LAN** em cada lâmpada no app Yeelight | Opção ativa |
| 0.2 | Confirme que computador e lâmpadas estão no mesmo Wi-Fi, sem rede de convidados | — |
| 0.3 | Instale com `instalar.bat` e inicie com `iniciar.bat` | Navegador abre em `http://localhost:8765` |
| 0.4 | Abra **Diagnóstico** | Interfaces, UDP e multicast com status OK ou explicado |

## 1. Descoberta

| # | Passo | Resultado esperado |
|---|---|---|
| 1.1 | Aguarde até 10 s após iniciar | Todas as lâmpadas aparecem em *Dispositivos* com modelo e firmware |
| 1.2 | Compare os controles exibidos com o modelo, por exemplo uma lâmpada branca sem a aba *Cor* | Somente os controles suportados aparecem |
| 1.3 | Desligue uma lâmpada no interruptor, religue e aguarde | Ela é anunciada e volta a *online* sem busca manual |
| 1.4 | Clique em **Procurar** | Nenhuma lâmpada é duplicada |
| 1.5 | Se alguma não for encontrada, use **Adicionar por IP** com o IP visto no roteador | A lâmpada é adicionada e depois associada ao ID real |
| 1.6 | Em PC com várias interfaces (ex.: VPN), escolha a interface em *Configurações → Rede* | A busca usa a interface escolhida |

## 2. Comandos

Para cada lâmpada:

| # | Passo | Resultado esperado |
|---|---|---|
| 2.1 | Ligar e desligar pelo cartão | O estado muda **depois** da confirmação, com indicador de pendência rápido |
| 2.2 | Arrastar o brilho de 1% a 100% rapidamente | Sem travar e sem erro de limite. O brilho final corresponde ao slider |
| 2.3 | Temperatura de cor: extremos e predefinições | A lâmpada segue a faixa do modelo, por exemplo 1700–6500 K ou 2700–6500 K |
| 2.4 | Cor pela roda e pelas cores favoritas (modelos coloridos) | A cor da lâmpada corresponde à da interface |
| 2.5 | Efeitos *Vela*, *Festa* e *Alerta*. Depois, *Parar efeito* | O efeito roda e para. *Alerta* volta ao estado anterior |
| 2.6 | Ajustes → **Renomear na lâmpada** | O nome aparece também no app Yeelight |
| 2.7 | Ajustes → **Salvar como padrão** | Após cortar e religar a energia, a lâmpada acende nesse estado |
| 2.8 | Mudar o estado pelo app oficial ou pelo interruptor | A interface do LumiControl atualiza sozinha em até ~1 s (notificação) |

## 3. Grupos, ambientes e cenas

| # | Passo | Resultado esperado |
|---|---|---|
| 3.1 | Crie ambientes e mova as lâmpadas | Organização persiste após reiniciar |
| 3.2 | *Ligar/Apagar todas* com uma lâmpada desligada da energia | As demais respondem, e o relatório indica a falha da lâmpada offline |
| 3.3 | Aplique cada cena pronta | Lâmpadas sem cor recebem brilho e temperatura equivalentes |
| 3.4 | *Salvar estado atual* como cena, alterar as luzes e reaplicar | Volta exatamente ao estado salvo |

## 4. Rede: troca de IP, offline e reconexão

| # | Passo | Resultado esperado |
|---|---|---|
| 4.1 | Desligue uma lâmpada da energia | Em até ~1 min ela fica *offline*. Comandos para ela falham com mensagem clara |
| 4.2 | Religue | Volta a *online* sozinha |
| 4.3 | No roteador, troque o IP reservado de uma lâmpada (ou force a renovação do DHCP) e reinicie-a | O LumiControl atualiza o IP e **mantém** nome, ambiente e cenas, sem duplicar |
| 4.4 | Reinicie o roteador | Todas voltam a *online* sem reiniciar o LumiControl |
| 4.5 | Abra o app oficial ao mesmo tempo | Os dois funcionam (a lâmpada aceita até 4 conexões) |

## 5. Automações

| # | Passo | Resultado esperado |
|---|---|---|
| 5.1 | Crie uma automação para daqui a 2 minutos | Ela executa no horário e mostra notificação na interface |
| 5.2 | Use *Executar agora* em uma sequência com espera | Ações executadas em ordem |
| 5.3 | *Nascer do sol* de 2 min | Acendimento gradual |
| 5.4 | *Pausar por 1 hora* | Não executa durante a pausa |
| 5.5 | Reinicie o computador com o início automático ativo | O LumiControl inicia sozinho e as automações continuam |

## 6. Acesso pelo celular e segurança

| # | Passo | Resultado esperado |
|---|---|---|
| 6.1 | Sem liberar a rede, acesse `http://<IP-do-PC>:8765` pelo celular | Não conecta (servidor só em 127.0.0.1) |
| 6.2 | Defina senha, ative *Acesso pela rede local* e reinicie | O celular conecta e pede a senha |
| 6.3 | Erre a senha 5 vezes | Bloqueio temporário de tentativas |
| 6.4 | No celular, tente *Reiniciar servidor* ou *Atualizar* | Ação negada (somente no computador) |
| 6.5 | Verifique que **nenhum** redirecionamento de porta foi criado no roteador | Nenhum |

## 7. Atualização e reversão

| # | Passo | Resultado esperado |
|---|---|---|
| 7.1 | *Configurações → Sistema → Verificar* | Informa a versão mais recente |
| 7.2 | Quando houver nova versão: *Atualizar* | Backup criado. Após reiniciar, dados e configurações preservados |
| 7.3 | *Restaurar* (ou `atualizar.bat /rollback`) | Volta à versão anterior com o banco anterior |

## Registro dos resultados

Para cada modelo testado, anote:
- modelo e firmware, que aparecem no Diagnóstico;
- os passos que **passaram** e os que **falharam**;
- para cada falha, a mensagem de erro e o trecho do log, **sem IPs nem nomes da rede**.
