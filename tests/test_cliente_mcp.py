"""Cliente MCP do agente contra o servidor real (uvicorn numa thread), sem mocks."""

import io
import json
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
import time
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from conftest import SEGREDO

from agente_salas.cli import main
from agente_salas.cliente_mcp import ClienteMcp, ErroMcp, ToolInexistente, pedido_de_entrada, texto_do_resultado
from servidor_mcp.app import criar_servidor
from servidor_mcp.registro import RegistroDeRequests

TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"
TP = f"00-{TRACE}-00f067aa0ba902b7-01"
H = lambda hora: f"2026-11-10T{hora}:00-03:00"  # noqa: E731
PEDIDO = {"sala": "sala-garagem", "inicio": H("09:00"), "fim": H("10:00"), "responsavel": "Marty"}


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
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    uv = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    thread = threading.Thread(target=uv.run, kwargs={"sockets": [sock]})
    thread.start()
    while not uv.started:
        time.sleep(0.01)
    yield SimpleNamespace(url=f"http://127.0.0.1:{sock.getsockname()[1]}/mcp", log=log, recebidos=recebidos)
    uv.should_exit = True
    thread.join()
    sock.close()


def metodos(servidor):
    return [r.corpo["method"] for r in servidor.recebidos]


def conflito(servidor, cliente=None, **kw):
    """Ocupa sala-garagem e pede a mesma: devolve o input_required cru."""
    cliente = cliente or ClienteMcp(servidor.url)
    cliente.chamar_tool("reservar_sala", {**PEDIDO, "responsavel": "Doc"})
    return cliente, cliente.chamar_tool("reservar_sala", PEDIDO, **kw)


def test_tools_list_antes_do_primeiro_call_e_so_uma_vez(servidor):
    cliente = ClienteMcp(servidor.url)
    cliente.chamar_tool("listar_salas", {})
    cliente.chamar_tool("listar_salas", {})
    assert metodos(servidor) == ["tools/list", "tools/call", "tools/call"]
    assert [l.split()[1] for l in servidor.log.getvalue().splitlines()] == ["metodo=tools/list", "metodo=tools/call", "metodo=tools/call"]
    ClienteMcp(servidor.url).chamar_tool("listar_salas", {})
    assert metodos(servidor).count("tools/list") == 2


def test_le_a_versao_da_politica(servidor):
    assert ClienteMcp(servidor.url).ler_versao_da_politica() == "2026-11-01"


def test_todo_request_leva_meta_e_headers_espelhados(servidor):
    cliente, _ = conflito(servidor)
    cliente.ler_versao_da_politica()
    assert len(servidor.recebidos) == 4
    for r in servidor.recebidos:
        meta = r.corpo["params"]["_meta"]
        assert meta["io.modelcontextprotocol/protocolVersion"] == "2026-07-28"
        assert meta["io.modelcontextprotocol/clientCapabilities"] == {"elicitation": {"form": {}}}
        assert meta["io.modelcontextprotocol/clientInfo"]["name"]
        assert r.headers["mcp-protocol-version"] == "2026-07-28"
        assert r.headers["mcp-method"] == r.corpo["method"]
        assert r.headers["content-type"] == "application/json"
        assert "text/event-stream" in r.headers["accept"]
        esperado = {"tools/call": r.corpo["params"].get("name"), "resources/read": r.corpo["params"].get("uri")}
        assert r.headers.get("mcp-name") == esperado.get(r.corpo["method"])
    assert [r.corpo["params"].get("uri") for r in servidor.recebidos if r.corpo["method"] == "resources/read"] == ["politica://uso"]
    assert len({r.corpo["id"] for r in servidor.recebidos}) == 4


def test_conflito_devolve_input_required_cru_e_o_retry_ecoa_o_estado(servidor):
    cliente, r = conflito(servidor)
    assert r["resultType"] == "input_required"
    # o cliente não respondeu sozinho: um único tools/call de conflito, e nada reservado nas alternativas
    assert metodos(servidor).count("tools/call") == 2  # a ocupação e o conflito
    chave, alternativas, estado = pedido_de_entrada(r)
    assert chave == "escolha_de_sala" and alternativas and alternativas[0] == "sala-fusca"

    final = cliente.chamar_tool("reservar_sala", PEDIDO, input_responses={chave: {"action": "accept", "content": {"sala": "sala-fusca"}}}, request_state=estado)
    assert final["resultType"] == "complete" and not final["isError"]
    assert final["structuredContent"]["reservado"] and final["structuredContent"]["sala"] == "sala-fusca"

    inicial, retry = servidor.recebidos[-2].corpo, servidor.recebidos[-1].corpo
    assert retry["id"] != inicial["id"]
    assert retry["params"]["requestState"] == estado  # byte a byte
    assert list(retry["params"]["inputResponses"]) == [chave]
    assert retry["params"]["arguments"] == inicial["params"]["arguments"]
    assert "requestState" not in inicial["params"] and "inputResponses" not in inicial["params"]


def test_recusa_nao_reserva(servidor):
    cliente, r = conflito(servidor)
    chave, _, estado = pedido_de_entrada(r)
    final = cliente.chamar_tool("reservar_sala", PEDIDO, input_responses={chave: {"action": "decline"}}, request_state=estado)
    assert final["structuredContent"]["reservado"] is False and final["structuredContent"]["motivo"] == "recusado"
    livre = cliente.chamar_tool("consultar_disponibilidade", {"sala": "sala-fusca", "inicio": PEDIDO["inicio"], "fim": PEDIDO["fim"]})
    assert livre["structuredContent"]["livre"] is True


def test_iserror_e_devolvido_com_a_mensagem_exata(servidor):
    r = ClienteMcp(servidor.url).chamar_tool("reservar_sala", {**PEDIDO, "sala": "sala-delorean"})
    assert r["isError"] is True and texto_do_resultado(r) == "Sala inexistente: sala-delorean"


def test_erro_jsonrpc_vira_excecao_com_codigo(servidor):
    cliente, r = conflito(servidor)
    chave, _, estado = pedido_de_entrada(r)
    adulterado = estado[:-1] + ("A" if estado[-1] != "A" else "B")
    with pytest.raises(ErroMcp) as e:
        cliente.chamar_tool("reservar_sala", PEDIDO, input_responses={chave: {"action": "decline"}}, request_state=adulterado)
    assert e.value.code == -32602 and e.value.status == 400 and e.value.message


def test_servidor_fora_do_ar_vira_erro_do_cliente():
    with pytest.raises(ErroMcp, match="inacessível"):
        ClienteMcp("http://127.0.0.1:1/mcp").ler_versao_da_politica()


def test_tool_inexistente_nao_chega_ao_tools_call(servidor):
    with pytest.raises(ToolInexistente, match="reservar_sala"):
        ClienteMcp(servidor.url).chamar_tool("apagar_tudo", {})
    assert metodos(servidor) == ["tools/list"]


def test_traceparent_mesmo_trace_id_e_span_novo_em_todos_os_requests(servidor):
    cliente = ClienteMcp(servidor.url)
    cliente.ler_versao_da_politica(TP)
    cliente.chamar_tool("reservar_sala", {**PEDIDO, "responsavel": "Doc"}, traceparent=TP)
    r = cliente.chamar_tool("reservar_sala", PEDIDO, traceparent=TP)
    chave, _, estado = pedido_de_entrada(r)
    cliente.chamar_tool("reservar_sala", PEDIDO, traceparent=TP, input_responses={chave: {"action": "decline"}}, request_state=estado)
    assert metodos(servidor) == ["resources/read", "tools/list", "tools/call", "tools/call", "tools/call"]
    tps = [l.split("traceparent=")[1] for l in servidor.log.getvalue().splitlines()]
    partes = [t.split("-") for t in tps]
    assert len(tps) == 5 and {p[1] for p in partes} == {TRACE}
    assert len({p[2] for p in partes}) == 5 and "00f067aa0ba902b7" not in {p[2] for p in partes}
    assert {p[3] for p in partes} == {"01"}


ZERO = f"00-{'0' * 32}-00f067aa0ba902b7-01"


@pytest.mark.parametrize("tp", [None, "lixo", "00-abc-def-01", TP.upper(), 42, ZERO])
def test_sem_traceparent_valido_o_campo_nao_vai(servidor, tp):
    cliente = ClienteMcp(servidor.url)
    assert cliente.ler_versao_da_politica(tp) == "2026-11-01"
    cliente.chamar_tool("listar_salas", {}, traceparent=tp)
    assert all("traceparent" not in r.corpo["params"]["_meta"] for r in servidor.recebidos)


def reservar_pelo_cli(servidor, monkeypatch, *extra):
    monkeypatch.setenv("MCP_URL", servidor.url)
    return main(["reservar", "sala=sala-garagem", f"inicio={H('09:00')}", f"fim={H('10:00')}", "responsavel=Marty", *extra])


def test_cli_conflito_com_escolha_fim_a_fim(servidor, monkeypatch, capsys):
    ClienteMcp(servidor.url).chamar_tool("reservar_sala", {**PEDIDO, "responsavel": "Doc"})
    assert reservar_pelo_cli(servidor, monkeypatch, "--escolha", "sala-fusca", "--traceparent", TP) == 0
    saida = json.loads(capsys.readouterr().out)
    assert saida["reservado"] and saida["sala"] == "sala-fusca"
    assert [m for m in metodos(servidor)].count("tools/list") == 2  # o do teste e o do CLI
    assert servidor.log.getvalue().count(f"traceparent=00-{TRACE}-") == 4  # resources/read, tools/list e os dois tools/call do CLI


def test_cli_recusa_e_erros(servidor, monkeypatch, capsys):
    ClienteMcp(servidor.url).chamar_tool("reservar_sala", {**PEDIDO, "responsavel": "Doc"})
    assert reservar_pelo_cli(servidor, monkeypatch, "--escolha", "recusar") == 0
    assert json.loads(capsys.readouterr().out)["motivo"] == "recusado"
    assert main(["reservar", "sala=sala-delorean", f"inicio={H('09:00')}", f"fim={H('10:00')}", "responsavel=Marty"]) == 1
    assert "Sala inexistente: sala-delorean" in capsys.readouterr().err
    monkeypatch.setenv("MCP_URL", "http://127.0.0.1:1/mcp")
    assert main(["reservar", *[f"{k}={v}" for k, v in PEDIDO.items()]]) == 1
    assert "inacessível" in capsys.readouterr().err


def test_flags_do_traceparent_sao_preservadas(servidor):
    cliente = ClienteMcp(servidor.url)
    cliente.chamar_tool("listar_salas", {}, traceparent=f"00-{TRACE}-00f067aa0ba902b7-00")
    flags = {l.split("traceparent=")[1].split("-")[3] for l in servidor.log.getvalue().splitlines()}
    assert flags == {"00"}


def test_request_state_com_espacos_vai_byte_a_byte(servidor):
    estranho = "  x=\n"
    with pytest.raises(ErroMcp):  # o selo recusa, mas o corpo enviado é o que vale aqui
        ClienteMcp(servidor.url).chamar_tool(
            "reservar_sala", PEDIDO, input_responses={"k": {"action": "decline"}}, request_state=estranho)
    assert servidor.recebidos[-1].corpo["params"]["requestState"] == estranho


def test_varias_threads_descobrem_as_tools_uma_vez_so(servidor):
    cliente = ClienteMcp(servidor.url)
    with ThreadPoolExecutor(16) as pool:
        list(pool.map(lambda _: cliente.chamar_tool("listar_salas", {}), range(30)))
    assert metodos(servidor).count("tools/list") == 1


def com_resposta(corpo):
    cliente = ClienteMcp("http://falso/mcp")
    cliente._http = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=corpo)))
    return cliente


@pytest.mark.parametrize("corpo", [
    {"jsonrpc": "2.0", "id": 1},
    {"jsonrpc": "2.0", "id": 1, "result": "x"},
    {"jsonrpc": "2.0", "id": 1, "error": "boom"},
    {"jsonrpc": "2.0", "id": 1, "result": {"contents": []}},
    {"jsonrpc": "2.0", "id": 1, "result": {"contents": [{"text": ""}]}},
])
def test_resposta_malformada_vira_erro_do_cliente(corpo):
    with pytest.raises(ErroMcp, match="malformada"):
        com_resposta(corpo).ler_versao_da_politica()


def test_tools_list_malformado_e_input_required_malformado_viram_erro_do_cliente():
    with pytest.raises(ErroMcp, match="malformada"):
        com_resposta({"jsonrpc": "2.0", "id": 1, "result": {}}).chamar_tool("listar_salas", {})
    with pytest.raises(ErroMcp, match="malformada"):
        pedido_de_entrada({"resultType": "input_required", "requestState": "x"})


def test_cli_com_resposta_malformada_sai_1_sem_traceback(monkeypatch, capsys):
    monkeypatch.setattr("agente_salas.cli.ClienteMcp", lambda url: com_resposta({"jsonrpc": "2.0", "id": 1, "result": {"contents": []}}))

    assert main(["reservar", *[f"{k}={v}" for k, v in PEDIDO.items()]]) == 1
    erro = capsys.readouterr().err
    assert "malformada" in erro and "Traceback" not in erro
