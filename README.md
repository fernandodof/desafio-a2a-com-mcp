# A Ponte: Central de Salas (MCP + A2A)

Dois processos da Hill Valley Tech para reservar salas de reunião:

- `servidor-mcp/` é o servidor MCP (Streamable HTTP, porta 7301, `/mcp`): três tools (`listar_salas`, `consultar_disponibilidade`, `reservar_sala`), o resource `politica://uso` e o ciclo de MRTR da reserva. Toda a regra de sala (janela, duração, conflito, alternativas) fica aqui.
- `agente/` é o agente (porta 7300, JSON-RPC em `/a2a`, card em `/.well-known/agent-card.json`): servidor A2A v1.0 por fora, cliente MCP por dentro, falando com o servidor por HTTP. Não tem LLM nem regra de sala.

O enunciado está em `docs/enunciado.md`; o plano e as decisões de cada etapa, em `docs/plano.md`; os critérios de aceite verificados, em `docs/checklist.md`.

## Como rodar

**Pré-requisitos:** [uv](https://docs.astral.sh/uv/) (ele baixa o Python 3.12 do projeto) e `python3` 3.10 ou superior para o validador, que só usa a biblioteca padrão.

```bash
git clone https://github.com/fernandodof/desafio-a2a-com-mcp.git
cd desafio-a2a-com-mcp
uv sync
```

**Segredo do `requestState`.** O servidor MCP sela o `requestState` com a chave `REQUEST_STATE_SECRET` (mínimo de 32 bytes) e **não sobe sem ela**. O comando para gerá-la e exportá-la está no bloco do terminal 1, abaixo; o valor não é impresso nem salvo em arquivo. O servidor lê a variável do ambiente (não lê `.env`; o `.env.example` só lista os nomes).

**Para reiniciar o servidor** (passo 12 do fluxo do avaliador), dê `Ctrl-C` e rode só `uv run servidor-mcp` **no mesmo terminal**, que ainda tem a variável. Não rode o `export` de novo: um segredo novo invalida o `requestState` (o retry dá `-32602`). Em outro terminal, exporte o mesmo valor que o servidor anterior usava.

**Subir os dois processos, cada um em um terminal:**

```bash
# terminal 1: servidor MCP (o stderr é o log de requests; deixe visível)
export REQUEST_STATE_SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")
uv run servidor-mcp
```

```bash
# terminal 2: agente (não precisa do segredo)
uv run agente
```

| Variável | Processo | Padrão | Para quê |
|---|---|---|---|
| `REQUEST_STATE_SECRET` | servidor MCP | sem padrão (obrigatória) | chave de integridade do `requestState` |
| `MCP_PORTA` | servidor MCP | `7301` | porta do servidor |
| `DIR_DADOS` | servidor MCP | `dados/` do repositório | só se o pacote for instalado fora do modo editável |
| `AGENTE_PORTA` | agente | `7300` | porta do agente (o card anuncia essa porta) |
| `MCP_URL` | agente e `agente-cli` | `http://127.0.0.1:7301/mcp` | onde está o servidor MCP |

**Validador**, em um terceiro terminal, com os dois processos **recém-iniciados** (as reservas ficam em memória: uma execução muda o resultado da seguinte, então reinicie os dois antes de rodar de novo):

```bash
python3 validador/validar.py --agente http://localhost:7300 --mcp http://localhost:7301
```

Imprime na primeira linha o trace-id da execução e sai com código 0 só se as 36 verificações passarem. Para conferir o `traceparent`, procure esse trace-id no stderr do terminal do servidor MCP: as linhas têm a forma `[mcp] metodo=tools/call id="..." traceparent=00-<trace-id>-<span-id>-01`. O `tools/list` do agente aparece antes do primeiro `tools/call` dele, e a reserva que passa pela pausa mostra dois `tools/call` com ids diferentes (o inicial e o retry). Para guardar o log, suba o servidor com `uv run servidor-mcp 2>&1 | tee servidor.log`.

**Testes** (sobem o servidor real numa porta livre; não precisam de processo rodando nem do segredo):

```bash
uv run pytest
```

**CLI** (cliente MCP puro, sem A2A; precisa do servidor MCP no ar). Em conflito, lista as alternativas e pergunta no terminal; `--escolha` responde direto:

```bash
uv run agente-cli reservar sala=sala-garagem inicio=2026-11-03T14:00:00-03:00 fim=2026-11-03T15:00:00-03:00 responsavel=Marty --escolha sala-mirante
```

**Pedido A2A à mão** (os dois processos no ar, corpo de `exemplos/wire/08-a2a-send-message.json`): a mensagem é `reservar sala=<id> inicio=<iso8601> fim=<iso8601> responsavel=<nome>`; para continuar uma Task pausada, um novo `SendMessage` com o `taskId` e o texto `escolha=<id da sala>` ou `escolha=recusar`.

## Onde a ponte acontece

No agente, em `agente/agente_salas/servidor_a2a.py`. A função `interpretar` (de `ExecutorDeReservas`) é o único ponto em que o resultado do MCP vira estado da Task: quando o resultado é `resultType: input_required`, ela extrai a chave, as alternativas e o `requestState` (`pedido_de_entrada`, em `agente/agente_salas/cliente_mcp.py`), guarda tudo no dict `pausas` da Task e chama `requer_escolha`, que põe a Task em `TASK_STATE_INPUT_REQUIRED` com a mensagem `alternativas: <ids>` na ordem do `enum`. O `requestState` fica só no agente e nunca vai ao cliente A2A. Quando chega o `SendMessage` com `taskId` e `escolha=...`, o SDK chama `execute` de novo e `_continuar` repete o `tools/call reservar_sala` por `ClienteMcp.chamar_tool(..., input_responses=..., request_state=...)`, com id de JSON-RPC novo, a mesma chave de `inputRequests` e o `requestState` ecoado sem abrir: é aí que o estado volta ao servidor. O servidor sela e verifica o estado em `servidor-mcp/servidor_mcp/app.py`: `reservar_sala` devolve o `InputRequiredResult` em conflito (o `RequestStateSecurity` configurado em `criar_servidor` o sela na saída e o verifica na entrada) e `retomar` conclui a reserva a partir do estado selado.

```text
cliente A2A          agente (servidor_a2a.py)                       servidor MCP (app.py)
SendMessage ───────► SUBMITTED, WORKING
                     chamar_tool(reservar_sala) ──────────────────► conflito
                     interpretar ◄── input_required + requestState selado
                     guarda em pausas[task_id]
◄─── INPUT_REQUIRED "alternativas: sala-fusca, sala-mirante"
SendMessage ───────► _continuar
(taskId, escolha=…)  chamar_tool(..., request_state=…, id novo) ──► verifica o selo, reserva
◄─── COMPLETED + artifact "reserva" ◄── complete
```

## Decisões técnicas

**Proteção do `requestState`.** O SDK `mcp` 2.3.0 faz o trabalho: `RequestStateSecurity(keys=[segredo], ttl=900)` cifra e autentica o estado com AES-256-GCM, usando uma chave derivada por HKDF da `REQUEST_STATE_SECRET` (mínimo de 32 bytes; `secrets.token_hex(32)` dá 64 caracteres). O selo é amarrado ao método, à tool, aos argumentos e à audiência (nome do servidor), então trocar um caractere, os argumentos ou o estado de outra tool dá `-32602`. A chave vem só do ambiente: ausente ou curta, o servidor não sobe (a mensagem não traz o valor). O estado carrega tudo para reconstruir o pedido (sala, intervalo, responsável e alternativas), então o servidor não guarda nada entre a pausa e o retry.

**Validade.** 900 s (15 minutos, dentro dos 5 a 30 do enunciado). Expirado ou adulterado: `-32602`. Sobrevive a um restart do servidor desde que o novo processo receba a mesma chave; com outra chave, `-32602`.

**Onde ficam as Tasks.** Em memória do processo do agente: o `InMemoryTaskStore` do SDK e o dict `pausas` do `ExecutorDeReservas` (task_id para chave, alternativas, argumentos, `traceparent` e `requestState`). A entrada de `pausas` é apagada em qualquer fim da Task. Um restart do agente perde as Tasks; o `requestState` do servidor não depende disso. As reservas também ficam em memória no servidor (o enunciado não exige persistência).

**Cliente MCP com `httpx` direto.** O `Client` do SDK responde a elicitation sozinho, e o ciclo fecharia sem voltar ao cliente A2A. `agente/agente_salas/cliente_mcp.py` monta cada request com `_meta` (`protocolVersion`, `clientCapabilities` com `elicitation.form`), os headers `MCP-Protocol-Version`, `Mcp-Method` e `Mcp-Name`, id novo por request e o `traceparent` da Task (mesmo trace-id, span novo). O agente descobre as tools por `tools/list` antes da primeira chamada.

**MRTR à mão.** `reservar_sala` devolve `InputRequiredResult` e lê `ctx.input_responses` e `ctx.request_state` no retry, em vez de usar `Resolve`/`Elicit` do SDK: com esses, `decline` e `cancel` viram `isError`, contra o enunciado. Assim a recusa conclui com `reservado: false`, sem `isError`.

**Regras só no servidor; agente sem LLM.** O agente só confere o formato do pedido e se a escolha está entre as alternativas que o servidor ofereceu. Não há SDK de modelo no projeto, e o mesmo pedido gera a mesma pausa.

**Limitações e armadilhas dos SDKs** (evidência em `docs/plano.md`; os contornos são pequenos e não reescrevem o protocolo):

- `a2a-sdk` 1.4.0 trata a ausência do header `A2A-Version` como 0.3 e recusa a chamada com `-32009` ("A2A version '0.3' is not supported by this handler. Expected version '1.0'."); o validador não o envia. O middleware `VersaoPadrao` (`servidor_a2a.py`) acrescenta `1.0` quando falta.
- A Task precisa ser enfileirada (`new_task_from_user_message`) antes do primeiro status, senão o SDK responde `-32006` ("Agent should enqueue Task before TaskStatusUpdateEvent event").
- `status.message` só vai ao `history` na transição seguinte. As funções `falhar` e `requer_escolha` publicam antes um `WORKING` com a mesma mensagem, para a linha aparecer no histórico como em `exemplos/wire/09-a2a-get-task-input-required.json`.
- Exceção comum numa tool do `mcp` 2.3.0 vira "Error executing tool ..." sem a causa; por isso os erros de regra voltam como `CallToolResult(is_error=True)`.
- O SDK recusa `Host` diferente de `127.0.0.1` ou `localhost` (421, proteção contra DNS rebinding); o servidor escuta só em `127.0.0.1`.
- Header que não bate com o corpo é recusado com `-32020`. O `tools/list` do agente ignora paginação (`nextCursor`): com três tools não faz diferença.
- Replay: o servidor não guarda nada, então não impõe uso único do `requestState`; ele pode ser reapresentado até expirar. Repetir a mesma sala dá `Conflito de horario`, mas outra alternativa do mesmo estado cria outra reserva.
- Limites da ponte, não corrigidos: `CancelTask` com continuação em voo cancela a Task, mas o retry ao MCP já saiu e a sala é reservada; se o MCP cair entre a pausa e a continuação, a pausa já foi apagada e a Task vai a `FAILED`, embora o `requestState` ainda valesse; Task pausada que nunca recebe continuação fica em memória até o restart do agente.

**O que não foi verificado:** só macOS, com o Python 3.12 do uv; as limitações acima foram descritas, não eliminadas.

## Saída do validador

Execução contra os dois processos recém-iniciados:

```text
trace-id desta execucao: cf2cecdb1054c53f6da04f6ef23ac029
procure esse valor no stderr do servidor MCP para conferir a propagacao do traceparent.

PASS 01 tools/list traz as tres tools
PASS 02 toda tool tem inputSchema de objeto
PASS 03 listar_salas devolve structuredContent e o mesmo JSON em texto
PASS 04 _meta sem protocolVersion devolve -32602 e HTTP 400
PASS 05 _meta sem clientCapabilities devolve -32602 e HTTP 400
PASS 06 tool inexistente e recusada, por -32602 ou por isError
PASS 07 resources/read de politica://uso devolve a politica
PASS 08 resources/read de URI inexistente devolve -32602
PASS 09 sala inexistente devolve isError com a mensagem exata
PASS 10 fora da janela devolve isError com a mensagem exata
PASS 11 duracao acima de 2h devolve isError com a mensagem exata
PASS 12 intervalo invertido devolve isError com a mensagem exata
PASS 13 conflito devolve input_required com inputRequests e requestState
PASS 14 a elicitation e form mode e oferece as alternativas na ordem certa
PASS 15 conflito sem a capability elicitation devolve -32021 e HTTP 400
PASS 16 retry com inputResponses e requestState conclui a reserva
PASS 17 requestState adulterado e rejeitado com -32602
PASS 18 argumentos adulterados no retry nao tomam efeito
PASS 19 recusa conclui sem reservar e sem isError
PASS 20 conflito sem alternativa possivel devolve isError com a mensagem exata

PASS 21 agent card responde 200 no well-known com JSON
PASS 22 o card declara a interface JSON-RPC com url e versao 1.0
PASS 23 o card declara a skill reservar-sala
PASS 24 SendMessage com sala livre conclui a Task
PASS 25 o artifact chama reserva e traz a versao da politica
PASS 26 GetTask devolve id, contextId e estado corrente
PASS 27 SendMessage com sala ocupada pausa a Task
PASS 28 a Task pausada lista as alternativas na ordem certa
PASS 29 escolha fora do enum mantem a Task pausada
PASS 30 a continuacao conclui a Task na sala escolhida
PASS 31 SendMessage em Task terminal e recusado
PASS 32 a recusa termina a Task em CANCELED
PASS 33 duas Tasks pausadas ao mesmo tempo concluem cada uma com a sua reserva
PASS 34 nenhuma resposta A2A carrega o requestState
PASS 35 sala inexistente termina a Task em FAILED com a mensagem da tool
PASS 36 o agente e deterministico: o mesmo pedido produz a mesma pausa

resumo: 36 passaram, 0 falharam, de 36 verificacoes
```
