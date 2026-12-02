# Checklist de entrega

Critérios de aceite do enunciado (`docs/enunciado.md`), cada um com a evidência. "validador N" é a verificação N do `validador/validar.py` (36 de 36 em processos recém-iniciados); "passo N" é o passo N do fluxo do avaliador, abaixo; os testes estão em `tests/` (`uv run pytest`). O clone do fork na `main` foi conferido depois do merge (seção "Depois do merge"). `tests/test_entrega.py` falha se sobrar um `[ ]` sem a nota "após o merge".

## Critérios de aceite

### Servidor MCP

- [x] Sobe na porta `7301` em Streamable HTTP e responde a `tools/list` com as três tools — validador 1; passo 2 (servidor em `7301`); `tests/test_servidor_base.py`
- [x] Toda tool tem `inputSchema` que é um objeto JSON Schema válido — validador 2
- [x] `listar_salas` devolve `structuredContent` conforme o `outputSchema` declarado e o mesmo JSON serializado em bloco de texto — validador 3; `tests/test_servidor_base.py`
- [x] Request sem `io.modelcontextprotocol/protocolVersion` ou sem `io.modelcontextprotocol/clientCapabilities` recebe `-32602` com HTTP `400` — validador 4 e 5; `tests/test_servidor_base.py`
- [x] `tools/call` de tool inexistente é recusado, por `-32602` ou por `isError` — validador 6
- [x] `resources/read` de `politica://uso` devolve o conteúdo de `dados/politica-de-uso.md`, e de URI inexistente devolve `-32602` — validador 7 e 8
- [x] Sala inexistente, janela violada, duração acima do limite e intervalo invertido devolvem `isError: true` com as mensagens exatas definidas neste enunciado — validador 9 a 12; `tests/test_regras.py`
- [x] O stderr do processo registra método, id e `traceparent` de cada request — passo 5 (stderr `[mcp] metodo=... id=... traceparent=...`); `tests/test_registro_e_config.py`

### MRTR

- [x] Reserva em intervalo ocupado devolve `resultType` igual a `input_required`, com uma única entrada em `inputRequests`, em form mode, e um `requestState` presente — validador 13; `tests/test_mrtr.py`
- [x] O `requestedSchema` é plano e restringe a escolha às alternativas calculadas pela regra do enunciado, na ordem definida — validador 14; `tests/test_mrtr.py`
- [x] O mesmo pedido, vindo de cliente que não declarou elicitation em form mode, recebe `-32021` com `data.requiredCapabilities` e HTTP `400` — validador 15; passo 13 (HTTP 400, `-32021`, `requiredCapabilities`)
- [x] O retry com `inputResponses` e `requestState` conclui a reserva e devolve `resultType` igual a `complete` — validador 16; passo 8
- [x] `requestState` adulterado recebe `-32602` — validador 17; passo 11 (`-32602`)
- [x] Um retry com argumentos adulterados não produz reserva com os valores adulterados — validador 18; `tests/test_mrtr.py`
- [x] Um retry com `requestState` válido conclui a reserva mesmo que o processo do servidor MCP tenha sido reiniciado entre o `input_required` e o retry — passo 12 (servidor reiniciado com o mesmo segredo, retry conclui); `tests/test_mrtr.py`
- [x] A chave de integridade vem de `REQUEST_STATE_SECRET`, com no mínimo 32 bytes, e não há segredo hardcoded no código — `config.ler_segredo` exige 32 bytes e o servidor não sobe sem a variável (`tests/test_mrtr.py`); `tests/test_entrega.py` (sem segredo hardcoded, nenhuma sequência de 64 hex fora dos hashes)
- [x] Recusa com `action` igual a `decline` conclui sem reservar e sem `isError` — validador 19; `tests/test_mrtr.py`

### Agente como host MCP

- [x] O log do servidor MCP mostra um `tools/list` antes do primeiro `tools/call` do agente — passo 5: `tools/list` antes do primeiro `tools/call` do agente; `tests/test_cliente_mcp.py`
- [x] O log do servidor MCP mostra o `traceparent` com o mesmo trace-id enviado pelo validador no header da chamada A2A — passo 5: o `traceparent` do validador (trace-id `cf2cecdb...`) aparece nos requests do agente no stderr do servidor; `tests/test_cliente_mcp.py`
- [x] Os requests do agente declaram a capability de elicitation em form mode — `tests/test_cliente_mcp.py` confere `_meta` e headers recebidos pelo servidor; validador 27 a 36 só passam com a capability

### Agente como servidor A2A

- [x] `GET /.well-known/agent-card.json` responde 200 com um card v1.0 válido — validador 21; passo 3
- [x] O card declara a interface JSON-RPC com a URL do endpoint e a versão de protocolo `1.0`, e uma skill de `id` `reservar-sala` — validador 22 e 23; passo 3
- [x] `SendMessage` com sala livre termina a Task em `TASK_STATE_COMPLETED` com o artifact `reserva` — validador 24
- [x] O artifact traz a reserva criada e o campo `politica` com o valor lido do resource — validador 25; passo 8
- [x] `GetTask` devolve `id`, `contextId`, estado corrente e o artifact quando existir — validador 26; `GetTask` nos passos 8 a 10
- [x] `SendMessage` referenciando Task em estado terminal é recusado com erro — validador 31; `tests/test_agente_a2a.py`
- [x] `SendMessage` pedindo uma sala inexistente termina a Task em `TASK_STATE_FAILED`, com a mensagem exata da tool visível no histórico — validador 35; passo 10

### A ponte

- [x] `SendMessage` pedindo sala ocupada deixa a Task em `TASK_STATE_INPUT_REQUIRED` com a linha `alternativas: ` listando os ids na ordem do `enum` — validador 27 e 28; passo 7
- [x] A continuação com `escolha=<id>` conclui a Task em `TASK_STATE_COMPLETED` com a reserva na sala escolhida — validador 30; passo 8
- [x] A continuação com `escolha=recusar` termina a Task em `TASK_STATE_CANCELED` — validador 32; passo 9
- [x] Escolha fora do `enum` mantém a Task em `TASK_STATE_INPUT_REQUIRED` — validador 29; `tests/test_ponte.py`
- [x] Duas Tasks pausadas ao mesmo tempo concluem cada uma com a sua reserva, sem trocar de `requestState` — validador 33; `tests/test_ponte.py`
- [x] O `requestState` não aparece em nenhuma resposta A2A — validador 34; `tests/test_ponte.py`

### Validação e entrega

- [x] `python3 validador/validar.py` passa nas 36 verificações, com os dois processos recém-iniciados, e termina com código de saída 0 — cópia limpa seguindo o README: 36 PASS, código de saída 0
- [x] `dados/`, `validador/` e `exemplos/` não foram alterados — `tests/test_entrega.py` (SHA-256 e lista de arquivos); `git diff --quiet upstream/main -- dados validador exemplos` vazio
- [x] O agente é determinístico: o mesmo pedido, enviado duas vezes, produz o mesmo resultado, e não há dependência de SDK de provedor de LLM no `package.json` ou no `pyproject.toml` — validador 36; `tests/test_entrega.py` (nenhum SDK de LLM em `pyproject.toml`, `uv.lock` nem imports)
- [x] O README tem as quatro seções exigidas, e os comandos funcionam a partir de um clone limpo — verificado numa cópia limpa e depois num `git clone` do fork na `main` (`ae99cba`): `uv sync`, subida dos dois processos e validador conforme o README, 36 de 36

## Fluxo do avaliador

Feito à mão (curl/httpx) contra processos novos, em cópia do repositório sem `.env`, `.venv` nem arquivos não versionados. O validador (passo 4) rodou num par de processos separado, porque suja o estado em memória.

| # | Passo | Resultado |
|---|---|---|
| 1 | Clonar o fork em pasta limpa e seguir só o README | cópia limpa (`git ls-files -co --exclude-standard`) e `git clone` do fork na `main` (`ae99cba`): `uv sync` e comandos do README, OK |
| 2 | Subir servidor MCP e agente, stderr do servidor visível | OK: `uv run servidor-mcp` (com segredo temporário) e `uv run agente` |
| 3 | `curl .../.well-known/agent-card.json` contra `exemplos/wire/07-a2a-agent-card.json` | OK: interface `JSONRPC`, `protocolVersion` `1.0`, URL terminada em `/a2a`, skill `reservar-sala` |
| 4 | Validador | OK: 36 de 36, código de saída 0 (saída no README) |
| 5 | stderr: `tools/list` antes do primeiro `tools/call` e o trace-id do validador | OK: `resources/read`, `tools/list`, `tools/call` do agente, todos com o trace-id impresso pelo validador |
| 6 | Par de `tools/call` de uma reserva com pausa, ids diferentes | OK: ids `72f0a50bdf5e6d20` e `4a904698a0160bd2`, mesmo trace-id |
| 7 | `SendMessage` com o corpo de `exemplos/wire/08-a2a-send-message.json` | OK: `TASK_STATE_INPUT_REQUIRED`, `alternativas: sala-fusca, sala-mirante` |
| 8 | `escolha=sala-mirante` e `GetTask` | OK: `TASK_STATE_COMPLETED`, artifact `reserva` com `sala-mirante` e `politica` `2026-11-01` |
| 9 | Repetir o 7 e `escolha=recusar` | OK: pausa e `TASK_STATE_CANCELED` (depois do passo 8 a sala `sala-mirante` já está ocupada, então a linha trouxe só `alternativas: sala-fusca`) |
| 10 | `sala=sala-inexistente` | OK: `TASK_STATE_FAILED`, `Sala inexistente: sala-inexistente` no histórico |
| 11 | Corpo de `exemplos/wire/03-tools-call-conflito-input-required.json`, `requestState` com um caractere trocado | OK: `-32602` |
| 12 | Mesmo `requestState` sem alterar, servidor MCP reiniciado (mesmo segredo) antes do retry | OK: `resultType` `complete`, reserva em `sala-fusca` |
| 13 | Mesmo conflito sem `elicitation` nas capabilities | OK: HTTP 400, `-32021`, `requiredCapabilities` `{"elicitation": {"form": {}}}` |

## Depois do merge (dono do repositório)

- [x] Clonar o fork na `main` em uma pasta limpa, seguir só o README e rodar o validador (36 de 36) — `git clone` de `ae99cba`: `uv sync`, 223 testes, servidor MCP e agente subidos, card 200, validador 36 PASS com saída 0, trace-id impresso presente em 8 linhas do stderr do servidor
- [x] Repetir `git diff --quiet upstream/main -- dados validador exemplos` na `main` do fork — vazio no clone de `ae99cba`
