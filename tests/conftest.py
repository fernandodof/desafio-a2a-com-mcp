import io

import pytest
from starlette.testclient import TestClient

from servidor_mcp.app import criar_servidor
from servidor_mcp.registro import RegistroDeRequests

PROTOCOLO = "2026-07-28"
SEGREDO = "segredo-de-teste-" + "x" * 32  # só para os testes; o real vem do ambiente
CAPACIDADES = {"elicitation": {"form": {}}}


@pytest.fixture
def saida():
    return io.StringIO()


@pytest.fixture
def cliente(saida):
    app = RegistroDeRequests(criar_servidor(SEGREDO).streamable_http_app(), saida=saida)
    with TestClient(app, base_url="http://127.0.0.1:7301") as novo:
        yield novo


def meta(**extra):
    return {
        "io.modelcontextprotocol/protocolVersion": PROTOCOLO,
        "io.modelcontextprotocol/clientCapabilities": CAPACIDADES,
        **extra,
    }


def chamar(cliente, metodo, params=None, *, id_=1, meta_do_pedido=None, cabecalhos=None):
    """POST de um request MCP, com os headers que o transporte espelha do corpo."""
    params = dict(params or {})
    params["_meta"] = meta() if meta_do_pedido is None else meta_do_pedido
    headers = {
        "content-type": "application/json",
        "accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": PROTOCOLO,
        "Mcp-Method": metodo,
    }
    if metodo == "tools/call":
        headers["Mcp-Name"] = params["name"]
    if metodo == "resources/read":
        headers["Mcp-Name"] = params["uri"]
    headers.update(cabecalhos or {})
    resposta = cliente.post(
        "/mcp", json={"jsonrpc": "2.0", "id": id_, "method": metodo, "params": params}, headers=headers
    )
    return resposta
