import contextlib
import io
import json
import socket
import threading
import time
from types import SimpleNamespace

import pytest
import uvicorn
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


@contextlib.contextmanager
def subir(app):
    """Serve um app ASGI com uvicorn numa thread e porta livre; entrega a porta."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    uv = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    thread = threading.Thread(target=uv.run, kwargs={"sockets": [sock]})
    thread.start()
    while not uv.started:
        time.sleep(0.01)
    try:
        yield sock.getsockname()[1]
    finally:
        uv.should_exit = True
        thread.join()
        sock.close()


class Gravador:
    """ASGI que guarda headers e corpo de cada POST antes de passar ao servidor."""

    def __init__(self, app, recebidos):
        self.app, self.recebidos = app, recebidos

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await self.app(scope, receive, send)
        corpo = b""
        while True:
            m = await receive()
            corpo += m.get("body", b"")
            if not m.get("more_body"):
                break
        self.recebidos.append(SimpleNamespace(
            headers={k.decode().lower(): v.decode() for k, v in scope["headers"]}, corpo=json.loads(corpo)))
        entregue = False

        async def repetir():
            nonlocal entregue
            if entregue:
                return await receive()
            entregue = True
            return {"type": "http.request", "body": corpo, "more_body": False}

        await self.app(scope, repetir, send)


@pytest.fixture
def servidor():
    log, recebidos = io.StringIO(), []
    app = Gravador(RegistroDeRequests(criar_servidor(SEGREDO).streamable_http_app(), saida=log), recebidos)
    with subir(app) as porta:
        yield SimpleNamespace(url=f"http://127.0.0.1:{porta}/mcp", log=log, recebidos=recebidos)
