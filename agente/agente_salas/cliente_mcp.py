"""Cliente MCP do agente: JSON-RPC por httpx, sem sessão, com o input_required cru.

Cada request é autocontido (`_meta`, headers e id próprios). O cliente nunca responde
a uma elicitation: devolve o resultado `input_required` e quem chamou decide.
"""

import json
import re
import secrets
import threading

import httpx

PROTOCOLO = "2026-07-28"
URL_PADRAO = "http://127.0.0.1:7301/mcp"
URI_POLITICA = "politica://uso"
CLIENT_INFO = {"name": "agente-central-de-salas", "version": "1.0.0"}
CAPACIDADES = {"elicitation": {"form": {}}}
# W3C trace context, só na forma que o validador usa (hex minúsculo, versão 00).
TRACEPARENT = re.compile(r"00-([0-9a-f]{32})-[0-9a-f]{16}-([0-9a-f]{2})")


class ErroMcp(Exception):
    """Erro JSON-RPC (ou de transporte, com `code` None) do servidor MCP."""

    def __init__(self, code, message, data=None, status=None):
        super().__init__(f"{message} (código {code})" if code is not None else message)
        self.code, self.message, self.data, self.status = code, message, data, status


class ToolInexistente(ErroMcp):
    pass


def _malformada(o_que):
    return ErroMcp(None, f"Resposta MCP malformada: {o_que}")


def _traceparent_filho(recebido):
    """Mesmo trace-id do recebido com span-id novo; sem traceparent válido, None (o campo não vai)."""
    achou = TRACEPARENT.fullmatch(recebido) if isinstance(recebido, str) else None
    if not achou or achou[1] == "0" * 32:  # trace-id zerado é inválido no W3C
        return None
    return f"00-{achou[1]}-{secrets.token_hex(8)}-{achou[2]}"


def texto_do_resultado(resultado):
    """Texto exato do conteúdo de um resultado de tool (a mensagem, quando `isError`)."""
    return "".join(p.get("text", "") for p in resultado.get("content", []))


def pedido_de_entrada(resultado):
    """De um `input_required`: (chave, alternativas do enum, requestState). O estado segue opaco."""
    try:
        ((chave, pedido),) = resultado["inputRequests"].items()
        (campo,) = pedido["params"]["requestedSchema"]["properties"].values()
        return chave, campo["enum"], resultado["requestState"]
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise _malformada(f"input_required fora do formato ({type(e).__name__})") from e


class ClienteMcp:
    def __init__(self, url=URL_PADRAO):
        self.url = url
        self._http = httpx.Client(timeout=30)
        self._tools = None  # nomes vindos de tools/list; o objeto vivo guarda, o protocolo não
        self._trava = threading.Lock()  # várias Tasks (threads) descobrem uma vez só

    def _requisitar(self, metodo, params, nome=None, traceparent=None):
        meta = {
            "io.modelcontextprotocol/protocolVersion": PROTOCOLO,
            "io.modelcontextprotocol/clientInfo": CLIENT_INFO,
            "io.modelcontextprotocol/clientCapabilities": CAPACIDADES,
        }
        if filho := _traceparent_filho(traceparent):
            meta["traceparent"] = filho
        cabecalhos = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOLO,
            "Mcp-Method": metodo,
        }
        if nome:
            cabecalhos["Mcp-Name"] = nome
        corpo = {"jsonrpc": "2.0", "id": secrets.token_hex(8), "method": metodo, "params": {**params, "_meta": meta}}
        try:
            resposta = self._http.post(self.url, json=corpo, headers=cabecalhos)
        except httpx.HTTPError as e:
            raise ErroMcp(None, f"Servidor MCP inacessível em {self.url}: {e}") from e
        try:
            mensagem = resposta.json()
        except ValueError:
            mensagem = None
        if not isinstance(mensagem, dict):
            raise ErroMcp(None, f"Resposta que não é JSON-RPC (HTTP {resposta.status_code})", status=resposta.status_code)
        if "error" in mensagem:
            e = mensagem["error"]
            if not isinstance(e, dict):
                raise _malformada(f"error não é um objeto ({e!r:.60})")
            raise ErroMcp(e.get("code"), e.get("message", ""), e.get("data"), resposta.status_code)
        if not isinstance(mensagem.get("result"), dict):
            raise _malformada("sem result")
        return mensagem["result"]

    def _descobrir(self, traceparent):
        with self._trava:
            if self._tools is None:
                # shortcut: ignora paginação (nextCursor); o servidor tem 3 tools, tratar quando houver mais de uma página.
                resultado = self._requisitar("tools/list", {}, traceparent=traceparent)
                try:
                    self._tools = [t["name"] for t in resultado["tools"]]
                except (KeyError, TypeError) as e:
                    raise _malformada(f"tools/list fora do formato ({type(e).__name__})") from e
            return self._tools

    def ler_versao_da_politica(self, traceparent=None):
        resultado = self._requisitar("resources/read", {"uri": URI_POLITICA}, URI_POLITICA, traceparent)
        try:
            primeira = resultado["contents"][0]["text"].splitlines()[0]
        except (KeyError, IndexError, TypeError, AttributeError) as e:
            raise _malformada(f"resource da política fora do formato ({type(e).__name__})") from e
        chave, _, versao = primeira.partition(":")
        if chave.strip() != "versao" or not versao.strip():
            raise ErroMcp(None, f"Primeira linha da política sem versão: {primeira!r}")
        return versao.strip()

    def chamar_tool(self, nome, argumentos, *, traceparent=None, input_responses=None, request_state=None):
        """Devolve o `result` cru (com `resultType`). `isError` não é exceção; erro JSON-RPC é `ErroMcp`."""
        tools = self._descobrir(traceparent)
        if nome not in tools:
            raise ToolInexistente(None, f"Tool inexistente no servidor: {nome}. Disponíveis: {', '.join(tools)}")
        params = {"name": nome, "arguments": argumentos}
        if input_responses is not None:
            params["inputResponses"] = input_responses
        if request_state is not None:
            params["requestState"] = request_state
        return self._requisitar("tools/call", params, nome, traceparent)
