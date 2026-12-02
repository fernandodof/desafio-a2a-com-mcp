# Plano de execução

Enunciado original: [enunciado.md](enunciado.md). O `README.md` da raiz é a documentação da entrega; os critérios de aceite estão em [checklist.md](checklist.md).

Cada tarefa tem uma issue no GitHub, é feita uma de cada vez, em uma branch própria, e entra na `main` por PR.

## O que o desafio exige, em uma página

- Dois processos separados: servidor MCP (`7301`, `/mcp`, Streamable HTTP) e agente (`7300`, `/a2a`, card em `/.well-known/agent-card.json`). O agente fala com o servidor por HTTP.
- Sem LLM no caminho de execução; o agente é determinístico. O agente não tem regra de negócio de sala: conflito, política e alternativas são do servidor.
- Nada de sessão: cada request MCP leva `protocolVersion` e `clientCapabilities` no `_meta`; nada se infere de request anterior.
- MRTR: conflito vira `input_required` (elicitation em form mode) com `requestState` selado (HMAC ou AEAD, expira entre 5 e 30 minutos, chave em `REQUEST_STATE_SECRET` com 32 bytes ou mais). O servidor não guarda nada entre a pausa e o retry; o retry vale depois de reiniciar o processo.
- A ponte: `input_required` vira `TASK_STATE_INPUT_REQUIRED` com a linha `alternativas: <ids>`; o `requestState` fica no agente, ligado à Task, e nunca aparece ao cliente A2A; a continuação repete o `tools/call` com id de JSON-RPC novo.
- Proibido alterar `dados/`, `validador/` e `exemplos/`. Toda a entrega na `main` do fork.

## Tarefas

| # | Tarefa | Entrega | Verificações do validador |
|---|---|---|---|
| T0 | Preparação | Clone, enunciado, plano, `.env.example`, hashes dos arquivos intocáveis | nenhuma |
| T1 | Spike de risco dos SDKs | Linguagem, MRTR, `requestState`, biblioteca A2A; código descartável, fora do commit | nenhuma |
| T2 | Servidor MCP base | Porta 7301, rejeições de `_meta`, `listar_salas`, resource, log no stderr | 1 a 8 |
| T3 | Regras das salas e reserva | Política, alternativas, `consultar_disponibilidade`, `reservar_sala` sem MRTR | 9 a 12 |
| T4 | MRTR | `input_required`, `requestState` selado, `-32021`, recusa, reinício | 13 a 20 |
| T5 | Agente como cliente MCP | Descoberta, `_meta`, headers, `input_required` cru, id novo, `traceparent` | pelo log do servidor |
| T6 | Agente como servidor A2A | Card, `SendMessage`, `GetTask`, Task, estado terminal, `FAILED` | 21 a 26, 31, 35 |
| T7 | A ponte | Pausa, `requestState` por Task, continuação, recusa, duas Tasks | 27 a 30, 32 a 34, 36 |
| T8 | Entrega | README, clone limpo, checklist, push | 1 a 36 |

Ordem: T0 → T1 → T2 → T3 → T4 → T5 → T6 → T7 → T8. O script de apoio (`scripts/`) cresce a cada tarefa.

## O validador, verificação por verificação

`python3 validador/validar.py --agente http://localhost:7300 --mcp http://localhost:7301`. As 20 primeiras falam HTTP direto com o servidor MCP; as 16 seguintes falam A2A com o agente. Rode sempre com os dois processos recém-iniciados: as reservas de uma execução mudam o resultado da seguinte. O validador imprime o trace-id que usa no `traceparent`; ele precisa aparecer no stderr do servidor MCP.

| Verificações | O que cobrem | Tarefa |
|---|---|---|
| 1 a 3 | `tools/list` com as três tools; `inputSchema` válido; `listar_salas` com `structuredContent` e texto iguais | T2 |
| 4 e 5 | `_meta` sem `protocolVersion` ou sem `clientCapabilities`: `-32602` e HTTP 400 | T2 |
| 6 a 8 | Tool inexistente recusada; resource da política; URI inexistente: `-32602` | T2 |
| 9 a 12 | Sala inexistente, janela, duração e intervalo invertido, com a mensagem exata | T3 |
| 13 e 14 | Conflito devolve `input_required`; elicitation em form mode com as alternativas na ordem certa | T4 |
| 15 | Sem a capability de elicitation: `-32021`, HTTP 400, `requiredCapabilities` | T4 |
| 16 a 19 | Retry conclui; `requestState` adulterado: `-32602`; argumentos adulterados no retry não tomam efeito (o selo do SDK os rejeita, e também o estado de outra tool); recusa sem `isError` | T4 |
| 20 | Conflito sem alternativa: `isError` com `Sem alternativas disponiveis no intervalo` | T4 |
| 21 a 23 | Card no well-known, interface JSON-RPC com `1.0`, skill `reservar-sala` | T6 |
| 24 a 26 | `SendMessage` livre conclui; artifact `reserva` com `politica`; `GetTask` | T6 |
| 27 a 30 | Sala ocupada pausa; lista de alternativas; escolha fora do `enum`; continuação conclui | T7 |
| 31 | `SendMessage` em Task terminal é recusado | T6 |
| 32 a 34 | Recusa cancela; duas Tasks pausadas; nenhuma resposta A2A carrega o `requestState` | T7 |
| 35 | Sala inexistente termina em `FAILED` com a mensagem da tool | T6 |
| 36 | Mesmo pedido, mesma pausa (determinismo) | T7 |

Os 11 pares de `exemplos/wire/` são o contrato exato: 01 a 06 e 11 são MCP; 07 a 10 são A2A.

## Arquivos que não podem mudar

SHA-256 do estado atual do starter (idêntico ao `upstream/main` em 2026-12-02). `tests/test_entrega.py` confere estes valores.

```text
3eea3712ec8a8ba42c90ed5bf3092e64020775e71e96f2a44f55e3a89d68eb08  dados/politica-de-uso.md
1758ee5a94a3221289d27b2ce8dc5f3fff0ba70251febc8b7aefe2bf2f921236  dados/reservas.json
9d10747ccafbc96c9dec2e7d31869b5d3dcd27d330ca61df9d90320b03b14c58  dados/salas.json
ccd6dd0727a179c71b1f4def751fec20a47d1fe92693ccb78bf2f06a7227bde1  validador/README.md
aa5380d0c29ad577b61bc57c1ba6cbeb939e898205b30efb08db6eb585ee03c9  validador/validar.py
b194d5be8ede0f10d0c2a92aa8a2cd073042afd9736ea270cb3f4f45e4e1f79a  exemplos/wire/01-tools-list.json
fcd5733d44f174ddb467d323b315adbbdbb22c24b032f358591c2b72399853d9  exemplos/wire/02-tools-call-livre.json
0e130459af5864d2a4bdb6f6a717f9a81c3893a5c76d896c25e08be4d727cb90  exemplos/wire/03-tools-call-conflito-input-required.json
9ef8b5131ae8c0de4aeda2bb8a53d69d60f84bd2c40e95ccab126cfe0ba09efc  exemplos/wire/04-tools-call-retry.json
885663eb5937dac585460a15777d93b929484be9452b274f44a2f4ddb20cb15d  exemplos/wire/05-resources-read-politica.json
893902eedcfc7878bfa5850bf732dc688973e4202b005410b220b36b8c17303f  exemplos/wire/06-erro-32021-sem-elicitation.json
4ebecdb1d78777fff477ebb712eb5309b7f58f4ca9ded750c3e575a8336ebde2  exemplos/wire/07-a2a-agent-card.json
461be9c8f727620e19be864e94747f6733b99fdb7b4577ca012d72ded8215b2e  exemplos/wire/08-a2a-send-message.json
17af483d5d3e3abe64896f036acf31f9292fd4725a08c2cb4e16da730f205fed  exemplos/wire/09-a2a-get-task-input-required.json
9aa25d8c4a00a03c66416bdc9faca622cee4a86d61c3845bde77bd01c6720bb0  exemplos/wire/10-a2a-send-message-continuacao.json
63d60f668758edc32cf768ace0c4bf3256a6b7a8945c4f63c4cb706fbd97f0b9  exemplos/wire/11-tools-call-retry-recusa.json
```

## Segurança e entrega

- O repositório é público: nenhuma chave versionada. `.env` fica fora do Git; `.env.example` lista só os nomes. O README nunca traz o valor de `REQUEST_STATE_SECRET`, só como gerá-lo.
- Antes de cada push, conferir que o valor de `REQUEST_STATE_SECRET` do `.env` não aparece em nenhum commit.
- Push e merge só quando o dono do repositório pedir.

## Resultado do spike (T1)

Spike com código descartável, fora do commit: um servidor MCP e um agente A2A mínimos, exercitados com `curl` e `httpx` contra o contrato de `exemplos/wire/`. O validador completo não foi rodado, porque as implementações eram parciais.

### Decisões

- **Linguagem:** Python, gerenciado por uv, com `requires-python = ">=3.12"` (o `python3` da máquina é 3.15; o uv fixa o 3.12 do projeto).
- **Servidor MCP:** `mcp==2.3.0`, `MCPServer` com Streamable HTTP. Alinhado à revisão `2026-07-28`; sem handshake, cada request é um POST com `_meta`.
- **Agente A2A:** `a2a-sdk==1.4.0` (extra `http-server`, que traz o `starlette`), com `uvicorn`. JSON-RPC por `create_jsonrpc_routes` e card por `create_agent_card_routes`. O card sai na forma da v1.0 (`supportedInterfaces`, `protocolBinding`, `protocolVersion`).
- **Cliente MCP do agente:** `httpx` direto, em JSON-RPC. Controla `_meta`, headers, id e `traceparent`, e enxerga o `input_required` cru. O cliente do SDK também permite isso (`session.call_tool(..., allow_input_required=True)`), mas o padrão dele (`Client`) resolve a elicitation sozinho, que é o que o desafio proíbe.
- **Versões:** todas travadas por igualdade no `pyproject.toml` e no `uv.lock` (T2).

### O que o SDK `mcp` 2.3.0 entrega

- **Rejeição de `_meta`:** sem `protocolVersion` ou sem `clientCapabilities`, o SDK responde `-32602` com HTTP 400, sem código nosso.
- **`requestState`:** `RequestStateSecurity(keys=[segredo], ttl=...)` sela com AES-256-GCM (cifra, então o conteúdo não é legível). Exige chave com 32 bytes ou mais e recusa chave menor. Sem `keys=`, usa uma chave efêmera do processo, que **não** sobrevive a um restart: é obrigatório passar `REQUEST_STATE_SECRET`. O `MCPServer` precisa de `name` quando a política é fornecida.
- **O selo vale também para:** expiração (`ttl`), método, nome da tool e digest dos `arguments`, e audiência (nome do servidor). Adulterar um caractere, mudar os argumentos ou trocar de pedido dá `-32602 "Invalid or expired requestState"`. Verificado.
- **Reinício:** o mesmo `requestState`, apresentado a um processo novo com a mesma chave, conclui a reserva. Verificado.
- **Fluxo escolhido para o MRTR:** a tool devolve `InputRequiredResult` à mão e lê `ctx.input_responses` e `ctx.request_state` no retry. O `requestState` interno é um JSON com o pedido e as alternativas, e o SDK o sela. O handler precisa validar o JSON que recebe de volta (um estado válido de outro formato passa pelo selo) e responder `-32602` se faltar campo.
- **Por que não `Resolve`/`Elicit`:** a resposta fica igual à de `exemplos/wire/03`, mas `decline` e `cancel` viram `isError: true` ("elicitation was decline"), contra o enunciado. Com o fluxo à mão, `decline` e `cancel` concluem com `reservado: false`, sem `isError`. Verificado.
- **`-32021`:** `raise MCPError(code=MISSING_REQUIRED_CLIENT_CAPABILITY, message=..., data={"requiredCapabilities": {"elicitation": {"form": {}}}})` sai com HTTP 400. Verificado. A checagem é nossa, antes de montar o `input_required`: `ctx.client_capabilities.elicitation.form`.
- **Outros comportamentos verificados:** tool inexistente vira `isError: true` (aceito pelo enunciado); URI inexistente em `resources/read` dá `-32602`; o resource sai com `text/markdown`. Uma exceção na tool vira `isError` com "Error executing tool ..." e a causa só no log do servidor.
- **O que não foi exercitado:** `outputSchema` e `structuredContent` de `listar_salas`, o log no stderr, os headers `Mcp-Method` e `Mcp-Name` recusados com `-32020`. Ficam para a T2.

### O que o SDK `a2a-sdk` 1.4.0 entrega

- **Card e rotas:** o card sai na forma de `exemplos/wire/07`. `SendMessage` e `GetTask` respondem no binding JSON-RPC. `GetTask` devolve a Task em `result` e não em `result.task`; o validador aceita as duas formas.
- **Estado terminal:** `SendMessage` em Task `COMPLETED` é recusado pelo próprio SDK (`-32004`). O `TaskUpdater` tem `submit`, `start_work`, `requires_input`, `complete`, `failed` e `cancel`.
- **Pausa e retomada:** `requires_input(mensagem)` deixa a Task em `TASK_STATE_INPUT_REQUIRED` com a mensagem; um `SendMessage` com `taskId` chama o `execute()` de novo, com `context.current_task` preenchido. Verificado.
- **`traceparent`:** o header chega em `context.call_context.state["headers"]`.
- **Armadilha 1:** o SDK trata a ausência do header `A2A-Version` como versão 0.3 e recusa a chamada (`-32009`). O validador não envia esse header. Solução: um middleware ASGI que acrescenta `A2A-Version: 1.0` quando falta.
- **Armadilha 2:** na primeira mensagem o executor precisa enfileirar a Task antes de qualquer atualização de status (`new_task_from_user_message` em `a2a.helpers.proto_helpers`), senão o SDK responde `-32006`.
- **Estado do `requestState`:** o SDK não tem lugar para ele. O agente o guarda por `task_id` em estrutura própria (T7).

### Limitações e riscos que continuam

- O validador ainda não foi rodado contra nada. O primeiro resultado real vem na T2.
- A dependência é de versões novas (`mcp` 2.x e `a2a-sdk` 1.x): qualquer atualização muda o comportamento. Por isso as versões ficam travadas.

## Estado do servidor MCP (T2)

- Código em `servidor-mcp/servidor_mcp/` (`app.py`, `registro.py`, `config.py`, `main.py`); testes em `tests/`. Sobe com `uv run servidor-mcp` em `http://127.0.0.1:7301/mcp` (porta por `MCP_PORTA`).
- O log do stderr é um middleware ASGI (`registro.py`), fora do SDK, para registrar também os requests que o SDK recusa antes de um handler. Formato: `[mcp] metodo=<m> id=<id> traceparent=<valor ou ->`.
- Validador contra o servidor da T2: as verificações 1 a 8 passam; 9 a 20 falham, como esperado.
- O log limpa o que vem do cliente: caracteres de controle viram `?`, cada campo é limitado a 200 caracteres e `traceparent` que não é texto vira `-`. Assim um request não forja linhas de log. Corpo acima de 4 MiB recebe 413, e cliente que desconecta no meio do corpo não chega ao SDK.
- O servidor escuta só em `127.0.0.1`. O SDK recusa valores de `Host` que não sejam `127.0.0.1` ou `localhost` (proteção contra DNS rebinding, `421`); `localhost:7301` é aceito. Nos testes, o cliente usa `base_url="http://127.0.0.1:7301"`.
- `MCP_PORTA` é validada (1 a 65535) e uma porta inválida para com mensagem clara. `DIR_DADOS` aponta para a pasta `dados/` quando o pacote é instalado fora do modo editável, em que a raiz do repositório não é achada; com `uv run` não é preciso.

## Estado do servidor MCP (T3)

- Regras puras em `servidor_mcp/dominio.py` (classe `Agenda`, sem SDK); as tools em `app.py` só traduzem. Salas e reservas iniciais vêm de `dados/` (leitura); reservas novas ficam em memória, com um lock no processo, e somem no restart. Nenhuma regra usa a data de hoje.
- `consultar_disponibilidade` devolve `{sala, inicio, fim, livre, conflitos}`; `reservar_sala` devolve o formato de `exemplos/wire/02` (`reserva` = `res-NNNN`, o seguinte ao maior existente; `politica` lida da linha `versao:` de `dados/politica-de-uso.md`).
- Erros de regra são devolvidos como `CallToolResult` com `isError: true` (não levantados): o SDK trocaria a mensagem por "Error executing tool <nome>" sem a causa.
- Ordem das validações: sala inexistente, formato das datas, `fim > inicio`, janela 08:00 a 20:00 (-03:00, após converter os dois instantes; as duas pontas têm de caber no dia do início), duração de no máximo 2 h. A ordem vem do validador: o intervalo invertido 10:00-09:00 está dentro da janela (verificação 12), e 07:00-08:00 e 09:00-12:00 só violam uma regra cada (10 e 11).
- Data sem fuso ou fora do ISO 8601: erro de execução `Data invalida: use ISO 8601 com fuso, como ...`, nunca traceback. Vale também para anos extremos (`0001`, `9999`), cuja conversão de fuso estoura.
- `responsavel` vazio ou com mais de 100 caracteres: `Responsavel invalido: informe o nome de quem reserva, com ate 100 caracteres` (texto nosso; o enunciado não fixa mensagem para este caso).
- `Agenda.alternativas` (até 3 salas livres de capacidade igual ou maior, por capacidade e depois `id`) é usada pela T4. `Agenda.reservar` levanta `ConflitoDeHorario` (subclasse de `ErroDeRegra`) em conflito.
- Validador: as verificações 1 a 12 passam.

## Estado do servidor MCP (T4)

- **Fluxo:** `reservar_sala` em conflito calcula as alternativas e devolve `InputRequiredResult` à mão: uma entrada `escolha_de_sala` (`elicitation/create`, form, `requestedSchema` com `sala` string restrita por `enum` às alternativas, na ordem de `Agenda.alternativas`) e um `requestState` JSON `{sala, inicio, fim, responsavel, alternativas}`, que o SDK sela (AES-256-GCM). Nada fica em memória entre a pausa e o retry. No retry (`ctx.request_state` presente) tudo vem do estado selado; os `arguments` do retry são ignorados (o SDK ainda rejeita, com `-32602`, argumentos diferentes dos selados).
- **Segredo:** `REQUEST_STATE_SECRET`, lido do ambiente em `criar_app()` (ou passado como parâmetro a `criar_app(segredo)` / `criar_servidor(segredo)`, para os testes). É usado como texto, sem decodificar hex (o SDK deriva a chave com HKDF), e exige 32 bytes ou mais em UTF-8: o `secrets.token_hex(32)` do README tem 64 caracteres. Ausente ou curto: `SystemExit` com mensagem em português e o servidor não sobe; a mensagem nunca traz o valor. Só o tamanho é conferido, não a aleatoriedade (`shortcut` em `config.ler_segredo`). Com a mesma chave, o estado selado antes de um restart vale depois (verificado contra o processo real); outra chave dá `-32602`.
- **TTL:** 900 s (15 min, dentro dos 5 a 30 do enunciado). Expirado: `-32602`.
- **Ordem das checagens no pedido inicial:** regras (sala, datas, janela, duração) como na T3; conflito; alternativas. Sem alternativa: `isError` com `Sem alternativas disponiveis no intervalo`, mesmo que o cliente não declare elicitation (não há o que elicitar). Com alternativas e sem `elicitation.form` declarado: `-32021` com `data.requiredCapabilities`, HTTP 400. Só então sai o `input_required`.
- **Retry, decisões:** `requestState` adulterado, expirado, de outra tool ou de outro pedido: `-32602` (SDK). Estado selado válido mas de outro formato: `-32602` (o handler valida o JSON). `inputResponses` ausente, sem a chave `escolha_de_sala` ou sem uma resposta de elicitation: `-32602` com mensagem citando a chave. `accept` com `sala` fora das alternativas seladas ou ausente: erro de execução (`isError`) `Escolha invalida: escolha uma destas salas: ...`, sem reserva; o estado continua válido até expirar. Sala escolhida ocupada durante a pausa: `isError` `Conflito de horario: ...`, sem nova rodada. `decline` e `cancel`: `complete`, sem `isError`, no formato de `exemplos/wire/11` (`reservado: false`, `motivo` `recusado` ou `cancelado`), sem reserva.
- **Replay:** o servidor não guarda nada entre a pausa e o retry, então não impõe uso único do `requestState`: ele vale até expirar e pode ser reapresentado. O conflito de horário limita o dano (repetir a mesma sala dá `Conflito de horario`, pois a sala já é do primeiro retry); escolher outra alternativa do mesmo estado cria outra reserva. O enunciado não exige uso único, e o agente da T5/T7 não repete o estado.
- **Testes:** `tests/test_mrtr.py`; a expiração usa um relógio forçado (`request_state.time` trocado por `monkeypatch`).
- Validador: as verificações 1 a 20 passam.

## Estado do agente (T5)

Só o cliente MCP, sem A2A (T6 e T7).

- **Estrutura:** `agente/agente_salas/cliente_mcp.py` (cliente) e `cli.py` (`agente-cli`). O pacote não importa nada de `servidor_mcp`: fala com o servidor por HTTP. Os testes (`tests/test_cliente_mcp.py`) sobem o servidor real com `uvicorn` numa thread e porta livre, e conferem o que ele recebeu (log e um ASGI que grava headers e corpo).
- **API:** `ClienteMcp(url)` (padrão `http://127.0.0.1:7301/mcp`; o CLI lê `MCP_URL`), síncrono (`httpx.Client`; a T6 pode chamar com `asyncio.to_thread`).
  - `ler_versao_da_politica(traceparent=None)`: `resources/read` de `politica://uso`, versão da primeira linha (`versao: 2026-11-01` vira `2026-11-01`).
  - `chamar_tool(nome, argumentos, *, traceparent=None, input_responses=None, request_state=None)`: devolve o `result` cru, com `resultType`.
  - `pedido_de_entrada(resultado)`: de um `input_required`, `(chave, alternativas do enum, requestState)`; o estado só é repassado. `texto_do_resultado(resultado)`: texto exato do conteúdo (a mensagem quando `isError`).
- **Cada request é autocontido:** `_meta` com `protocolVersion`, `clientInfo` e `clientCapabilities` `{"elicitation": {"form": {}}}`; headers `MCP-Protocol-Version`, `Mcp-Method` e `Mcp-Name` (tool ou URI). Nada vem de request anterior.
- **Descoberta e cache:** o primeiro `chamar_tool` do objeto faz `tools/list` e guarda os nomes; os seguintes não repetem, e um objeto novo descobre de novo. Tool que não está na lista: `ToolInexistente`, sem `tools/call`. `shortcut: ignora paginação (nextCursor) do tools/list, tratar se o servidor passar de uma página.` No CLI a ordem é `resources/read`, `tools/list`, `tools/call`.
- **Ids:** cada request leva `id` aleatório novo (`secrets.token_hex(8)`), inclusive o retry. O retry repete os `arguments` e ecoa o `requestState` sem abrir; a chave de `inputResponses` é a recebida.
- **traceparent:** o chamador passa o recebido (`00-<32 hex>-<16 hex>-<flags>`, hex minúsculo). Todo request da operação leva o mesmo trace-id, com span-id novo e as mesmas flags. Ausente ou malformado: o campo não vai e a chamada segue (não derruba).
- **Erros:** resposta JSON-RPC com `error` vira `ErroMcp` (`code`, `message`, `data`, `status` HTTP). Servidor inacessível ou resposta que não é JSON-RPC: `ErroMcp` com `code=None`. `isError: true` não é exceção: o resultado volta com a mensagem acessível por `texto_do_resultado` (a T6 a usa para pôr a Task em FAILED).
- **Elicitation:** nenhum callback; quem chama decide a resposta. Não usa o `Client` do SDK.
- **CLI:** `uv run agente-cli reservar sala=<id> inicio=<iso> fim=<iso> responsavel=<nome> [--escolha <id|recusar>] [--traceparent <valor>]`. Em conflito, sem `--escolha`, lista as alternativas e pergunta no terminal. Resultado em JSON no stdout; falha (erro JSON-RPC, `isError`, servidor fora do ar) vai ao stderr como `Erro: ...` com saída 1; uso errado sai 2.
- **Respostas fora do formato:** `result` ausente, `error` que não é objeto, política vazia, `tools/list` ou `input_required` sem os campos esperados viram `ErroMcp` com "Resposta MCP malformada", nunca `KeyError`/`IndexError` (o CLI sai 1 sem traceback). O `requestState` segue intacto, inclusive com espaços nas pontas (testado).
- **Trace:** `traceparent` com trace-id zerado é descartado como o malformado (regra do W3C); as flags recebidas (`00` ou `01`) são mantidas no filho.
- **Concorrência:** o cache de tools tem um `threading.Lock`, então várias Tasks em `asyncio.to_thread` descobrem uma vez só (testado com 16 threads e 30 chamadas). O `httpx.Client` e os ids aleatórios são seguros entre threads.

## Estado do agente (T6)

O agente como servidor A2A v1.0, no caminho sem pausa. O `input_required` é da T7.

- **Estrutura:** `agente/agente_salas/servidor_a2a.py` (card, `ExecutorDeReservas`, middleware de versão, `main`). Reusa o `ClienteMcp` da T5, um por processo, chamado com `asyncio.to_thread`. Não importa nada de `servidor_mcp` nem SDK de LLM. Testes em `tests/test_agente_a2a.py`, contra o servidor MCP real (fixture `servidor` e helper `subir` em `tests/conftest.py`).
- **Rodar:** `REQUEST_STATE_SECRET=<segredo> uv run servidor-mcp` e, em outro terminal, `uv run agente`. Variáveis: `AGENTE_PORTA` (padrão 7300, de 1 a 65535, senão sai com mensagem clara), `MCP_URL` (padrão `http://127.0.0.1:7301/mcp`). Host `127.0.0.1`, endpoint `/a2a`, card em `/.well-known/agent-card.json`. Dependência nova: `a2a-sdk[http-server]==1.4.0`.
- **Pedido:** `reservar sala=<id> inicio=<iso8601> fim=<iso8601> responsavel=<nome>`; `responsavel` pode ter espaços, `sala`, `inicio` e `fim` não. O agente confere só essa forma. Fora dela a Task termina em `TASK_STATE_FAILED` com `Pedido fora do formato. Use: <formato>` e nada é enviado ao MCP. Id de sala, datas, janela, duração e conflito são do servidor MCP: valores estranhos passam intactos e voltam como `isError`.
- **Fluxo:** a primeira mensagem enfileira a Task (`SUBMITTED`), depois `WORKING`; lê a versão da política, chama `reservar_sala` e passa o resultado por `interpretar`, o único ponto que decide o estado final (a T7 acrescenta ali o ramo `input_required`).
  - Sucesso: artifact `reserva` com o JSON `{reserva, sala, inicio, fim, responsavel, politica}` (`politica` é a versão lida do resource, não fixa) e `COMPLETED`.
  - `isError: true`: `FAILED`, com a mensagem exata da tool (`texto_do_resultado`) em `status.message`. O SDK 1.4.0 não copia a mensagem do estado final para `history` (só a do estado anterior); `status.message` é onde o validador (35) lê. Para a mensagem também ficar no histórico, o agente (`falhar`) publica a mesma mensagem num `WORKING` antes do `FAILED`: `history` fica `[usuário, agente]` e `status.message` continua igual.
  - `ErroMcp` (servidor fora do ar, JSON-RPC error, resposta malformada): `FAILED` com `Falha ao falar com o servidor MCP: <erro>`, sem traceback. Resposta sem `structuredContent` esperado: `FAILED` com mensagem própria.
  - Conflito (`input_required`): vira a pausa da T7 (seção abaixo).
- **traceparent:** o header do cliente A2A (`context.call_context.state["headers"]`) vai como `traceparent=` em todos os requests MCP da Task; sem header, o campo não vai.
- **Middleware `VersaoPadrao`:** o validador não envia `A2A-Version` e o SDK trataria a ausência como 0.3 (`-32009`); o middleware acrescenta `1.0` quando falta.
- **Erros inesperados:** exceção dentro do executor vira Task `FAILED` com `Erro interno do agente.` (o detalhe vai para o log do agente, nunca ao cliente). Erro de transporte ou resposta malformada do MCP (`ErroMcp` sem código) vira `Servidor MCP indisponível ou com resposta inválida.`, sem a URL interna. Erro JSON-RPC do MCP mantém o código e a mensagem.
- **Pedido:** tudo depois de `responsavel=` é o nome (texto extra é absorvido); a ordem dos campos é fixa.
- **GetTask:** devolve a Task em `result` (id, contextId, estado, artifacts, history). O SDK recusa `SendMessage` em Task terminal (`-32004`) e em `taskId` inexistente (erro `-32001`); ambos testados.
- **Prova de SUBMITTED e WORKING:** o teste usa um `InMemoryTaskStore` que registra cada estado salvo: `SUBMITTED`, `WORKING`, `COMPLETED`.
- **Mapa do validador:** 21 (card), 22 (interface JSONRPC 1.0), 23 (skill), 24 (sala livre conclui), 25 (artifact `reserva` com política), 26 (`GetTask`), 31 (Task terminal recusa `SendMessage`), 35 (sala inexistente em FAILED com a mensagem da tool). 27 a 30, 32 a 34 e 36 dependem da pausa (T7).

## Estado do agente (T7)

A ponte: o `input_required` do servidor MCP vira `TASK_STATE_INPUT_REQUIRED` e a continuação A2A vira o retry do `tools/call`. Código em `servidor_a2a.py` (`ExecutorDeReservas`), testes em `tests/test_ponte.py`.

- **Onde fica o estado:** `ExecutorDeReservas.pausas`, um dict `task_id -> Pausa` em memória do processo (a `Pausa` guarda a chave do `inputRequests`, o `requestState`, as alternativas, os argumentos originais e o `traceparent` da Task). O SDK `a2a-sdk` não tem lugar para o `requestState`, e um dict por Task evita misturar estados de Tasks diferentes. A entrada é apagada em qualquer fim da Task (concluída, falha, cancelada, recusa, `CancelTask`). `shortcut:` sem expiração própria: Task pausada que nunca recebe continuação fica na memória até o restart; o MCP expira o `requestState` em 15 min e o retry então falha com `-32602`. Trocar por TTL ou disco se o agente for de longa duração.
- **Fluxo:** (1) `SendMessage` novo: `ler_versao_da_politica` + `tools/call reservar_sala`; `interpretar` recebe o resultado. (2) Se vier `resultType: input_required`, `pedido_de_entrada` extrai `(chave, alternativas, requestState)`, o agente guarda a `Pausa` e `requer_escolha` põe a Task em `INPUT_REQUIRED` com `status.message` igual a `alternativas: a, b` na ordem do `enum` (única linha, sem prefixo). O `requestState` nunca vai ao A2A: não está no card, no artifact, em mensagem, no histórico, em erro nem no log. (3) `SendMessage` com `taskId`: o SDK chama `execute()` com `current_task`; `_continuar` confere a escolha e repete o `tools/call` com os argumentos guardados, id de JSON-RPC novo (o `ClienteMcp` gera), `inputResponses={chave: ...}` e o `requestState` ecoado sem abrir (é aqui que o estado volta ao servidor). O resultado passa por `interpretar` de novo.
- **Continuação `escolha=<id>` ou `escolha=recusar`:** o texto precisa ser exatamente `escolha=<valor sem espaços>`. `<id>` entre as alternativas guardadas: `accept` com `content.sala`; conclui `COMPLETED` com o artifact `reserva` (mesmo formato da T6). `recusar`: `decline`; o servidor responde `reservado: false` e a Task termina em `CANCELED` com a mensagem `Reserva recusada: nenhuma sala foi reservada.`
- **Decisões:**
  - *Escolha inválida* (fora do `enum` ou texto fora do formato): a Task continua `INPUT_REQUIRED` com a mesma linha `alternativas: ...`, o estado guardado permanece e nada vai ao MCP. O agente só confere se a escolha está entre as alternativas que o servidor ofereceu; a regra de negócio segue no servidor.
  - *Continuação sem estado guardado* (a Task existe no store mas a pausa não está no agente: só com store persistente ou outra continuação que já a levou): Task `FAILED` com `Esta Task não está aguardando uma escolha...`, sem chamar o MCP. Task terminal e `taskId` inexistente já são recusadas pelo SDK (`-32004`, `-32001`). Com `InMemoryTaskStore`, um restart do agente perde Tasks e estados juntos, então o cliente vê `-32001`.
  - *Duas continuações da mesma Task:* o `get` da pausa, a conferência e o `del` não têm `await` no meio, então só uma passa; o SDK também serializa as mensagens da mesma Task. O MCP é chamado uma vez (testado).
  - *`traceparent`:* todos os requests MCP da Task (inclusive o retry) usam o `traceparent` guardado, o do `SendMessage` que a abriu; o header da continuação é ignorado.
  - *Política:* relida no resource a cada continuação (a reserva nasce no retry), sem reaproveitar a versão da pausa.
  - *Erros do MCP no retry:* `isError` vira `FAILED` com a mensagem exata da tool (ex.: `Conflito de horario: a sala sala-fusca ja esta reservada nesse intervalo`); `ErroMcp` com código (ex.: estado expirado `-32602`) vira `FAILED` com `Falha ao falar com o servidor MCP (código -32602).`; sem código, `Servidor MCP indisponível ou com resposta inválida.`; outro `input_required` na continuação vira `FAILED`. Na continuação o texto do erro do servidor não vai ao cliente nem ao log, só o código: um MCP que ecoasse o `requestState` (inteiro, em pedaços ou em outra codificação) não o vazaria. O texto exato só passa no `isError` da tool.
  - *Histórico:* a mensagem da pausa fica em `status.message`, e na primeira pausa o agente a publica antes num `WORKING` para o `history` já trazer a linha, como em `exemplos/wire/09`. Nas escolhas inválidas não repete, para não duplicar o histórico a cada tentativa.
  - *Restart do servidor MCP entre a pausa e a continuação:* o `requestState` sobrevive (mesma chave), mas as reservas em memória do servidor não (verificado à mão).
- **`CancelTask`** numa Task pausada: apaga a `Pausa` e cancela a Task.
- **Limites conhecidos** (`shortcut:`): `CancelTask` durante uma continuação em voo cancela a Task, mas o retry ao MCP já saiu e a sala é reservada; o SDK não interrompe o HTTP em voo. Se o MCP cair entre a pausa e a continuação, a pausa já foi apagada e a Task vai a `FAILED`: o cliente perde a escolha, embora o `requestState` ainda valesse por até 15 min.
- **Mapa do validador:** 27 (pausa `INPUT_REQUIRED`), 28 (linha `alternativas:`), 29 (escolha fora do enum mantém a pausa), 30 (continuação conclui na sala escolhida), 32 (recusa vira `CANCELED`), 33 (duas Tasks pausadas, cada uma com o seu `requestState`), 34 (nenhuma resposta A2A com o `requestState`), 36 (mesma pausa, mesma mensagem). 31 e 35 são da T6. Resultado: 36 de 36.

## Estado da entrega (T8)

- **README:** substitui o do starter, com as quatro seções do enunciado (Como rodar, Onde a ponte acontece, Decisões técnicas, Saída do validador). A saída do validador é a de uma execução real (36 PASS, saída 0) contra processos recém-iniciados.
- **`docs/checklist.md`:** todos os critérios de aceite com a evidência, mais o fluxo do avaliador (13 passos) com o resultado de cada um. Ficam `[ ]` só os itens que dependem do clone do fork e do merge na `main`, com a nota "após o merge": o dono os fecha.
- **`tests/test_entrega.py`:** SHA-256 e lista de arquivos de `dados/`, `validador/` e `exemplos/`; estrutura; dependências por `==` e consistentes com o `uv.lock`; nenhum SDK de LLM; `.env` fora do Git e `.env.example` só com nomes; nenhuma sequência de 64 hex fora dos hashes conhecidos e o segredo local ausente dos arquivos versionados; segredo só do ambiente; seções, comandos, caminhos e identificadores do README; saída do validador com 36 PASS; checklist sem `[ ]` pendente (exceto "após o merge").
- **Verificação:** cópia limpa seguindo só o README (36 de 36, saída 0), fluxo do avaliador à mão (13 passos OK) e quebras propositais do teste de entrega, todas detectadas.
- **Fora do repositório:** push, merge e o clone do fork na `main` são do dono.

## Decisões em aberto

- ~~Onde as Tasks do agente ficam~~ (decidido na T7): memória do processo, tanto o `InMemoryTaskStore` do SDK quanto o dict `pausas` do executor; apagadas ao fim da Task, sem expiração própria. O enunciado só exige que o `requestState` do servidor sobreviva a um restart, e ele sobrevive; as Tasks do agente não (o validador não cobra). Ver "Estado do agente (T7)".

Nenhuma pendente. As limitações conhecidas (T7) estão documentadas no README, em Decisões técnicas.
