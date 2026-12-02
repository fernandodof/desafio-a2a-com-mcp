"""Servidor MCP base: tools declaradas, resource, rejeições de protocolo e log."""

import json

import jsonschema
import pytest
from conftest import PROTOCOLO, chamar, meta

from servidor_mcp import config
from servidor_mcp.registro import descrever

TOOLS = {"listar_salas", "consultar_disponibilidade", "reservar_sala"}
TRACEPARENT = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"


def resultado(resposta):
    return resposta.json()["result"]


def erro(resposta):
    return resposta.json()["error"]


def test_tools_list_traz_as_tres_tools(cliente):
    resposta = chamar(cliente, "tools/list")

    assert resposta.status_code == 200
    assert {t["name"] for t in resultado(resposta)["tools"]} == TOOLS


def test_toda_tool_tem_input_schema_valido(cliente):
    for tool in resultado(chamar(cliente, "tools/list"))["tools"]:
        esquema = tool["inputSchema"]
        assert esquema["type"] == "object", tool["name"]
        jsonschema.Draft202012Validator.check_schema(esquema)


def test_parametros_das_tools(cliente):
    tools = {t["name"]: t["inputSchema"] for t in resultado(chamar(cliente, "tools/list"))["tools"]}

    assert tools["listar_salas"]["properties"] == {}
    assert set(tools["consultar_disponibilidade"]["required"]) == {"sala", "inicio", "fim"}
    assert set(tools["reservar_sala"]["required"]) == {"sala", "inicio", "fim", "responsavel"}


def test_listar_salas_devolve_structured_content_e_o_mesmo_json_em_texto(cliente):
    resposta = chamar(cliente, "tools/call", {"name": "listar_salas", "arguments": {}})

    corpo = resultado(resposta)
    esperado = json.loads((config.DIR_DADOS / "salas.json").read_text(encoding="utf-8"))
    assert corpo["structuredContent"] == {"salas": esperado}
    assert json.loads(corpo["content"][0]["text"]) == corpo["structuredContent"]
    assert not corpo.get("isError")


def test_listar_salas_respeita_o_output_schema(cliente):
    tools = {t["name"]: t for t in resultado(chamar(cliente, "tools/list"))["tools"]}
    chamada = chamar(cliente, "tools/call", {"name": "listar_salas", "arguments": {}})

    jsonschema.validate(resultado(chamada)["structuredContent"], tools["listar_salas"]["outputSchema"])


def test_resultado_declara_o_tipo_complete(cliente):
    chamada = chamar(cliente, "tools/call", {"name": "listar_salas", "arguments": {}})

    assert resultado(chamada)["resultType"] == "complete"


def test_capabilities_de_tools_e_resources(cliente):
    descoberta = chamar(cliente, "server/discover")

    capacidades = resultado(descoberta)["capabilities"]
    assert "tools" in capacidades and "resources" in capacidades


@pytest.mark.parametrize("faltando", ["protocolVersion", "clientCapabilities"])
def test_request_sem_meta_obrigatorio_recebe_32602_e_http_400(cliente, faltando):
    parcial = meta()
    del parcial[f"io.modelcontextprotocol/{faltando}"]

    resposta = chamar(cliente, "tools/list", meta_do_pedido=parcial)

    assert resposta.status_code == 400
    assert erro(resposta)["code"] == -32602


def test_request_sem_nenhum_meta_recebe_32602_e_http_400(cliente):
    resposta = chamar(cliente, "tools/list", meta_do_pedido={})

    assert (resposta.status_code, erro(resposta)["code"]) == (400, -32602)


def test_nada_e_inferido_de_request_anterior(cliente):
    assert chamar(cliente, "tools/list").status_code == 200

    resposta = chamar(cliente, "tools/list", meta_do_pedido={})

    assert resposta.status_code == 400


def test_tool_inexistente_e_recusada(cliente):
    resposta = chamar(cliente, "tools/call", {"name": "apagar_tudo", "arguments": {}})

    corpo = resposta.json()
    assert corpo.get("error", {}).get("code") == -32602 or corpo["result"].get("isError") is True


def test_resource_da_politica(cliente):
    resposta = chamar(cliente, "resources/read", {"uri": "politica://uso"})

    conteudo = resultado(resposta)["contents"][0]
    arquivo = (config.DIR_DADOS / "politica-de-uso.md").read_text(encoding="utf-8")
    assert conteudo["text"] == arquivo
    assert conteudo["mimeType"] == "text/markdown"
    assert conteudo["text"].splitlines()[0] == "versao: 2026-11-01"


def test_resource_inexistente_recebe_32602(cliente):
    resposta = chamar(cliente, "resources/read", {"uri": "politica://nada"})

    assert erro(resposta)["code"] == -32602
    assert "result" not in resposta.json()


def test_header_que_nao_bate_com_o_corpo_e_recusado_com_32020(cliente):
    resposta = chamar(cliente, "tools/list", cabecalhos={"Mcp-Method": "tools/call"})

    assert resposta.status_code == 400
    assert erro(resposta)["code"] == -32020


def test_mcp_name_que_nao_bate_com_o_corpo_e_recusado_com_32020(cliente):
    resposta = chamar(
        cliente, "tools/call", {"name": "listar_salas", "arguments": {}},
        cabecalhos={"Mcp-Name": "reservar_sala"},
    )

    assert erro(resposta)["code"] == -32020


def test_stderr_registra_metodo_id_e_traceparent(cliente, saida):
    chamar(cliente, "tools/list", id_=42, meta_do_pedido=meta(traceparent=TRACEPARENT))

    assert f"[mcp] metodo=tools/list id=42 traceparent={TRACEPARENT}" in saida.getvalue()


def test_stderr_registra_request_recusado_e_sem_traceparent(cliente, saida):
    chamar(cliente, "tools/list", id_=7, meta_do_pedido={})

    assert "[mcp] metodo=tools/list id=7 traceparent=-" in saida.getvalue()


def test_stderr_registra_um_request_por_linha(cliente, saida):
    chamar(cliente, "tools/list", id_=1)
    chamar(cliente, "resources/read", {"uri": "politica://uso"}, id_="r-2")

    linhas = saida.getvalue().splitlines()
    assert len(linhas) == 2
    assert 'metodo=resources/read id="r-2"' in linhas[1]


@pytest.mark.parametrize("corpo", [b"nao e json", b"[1, 2]", b"{}"])
def test_descrever_nao_quebra_com_corpo_estranho(corpo):
    assert descrever(corpo).startswith("metodo=")


def test_porta_padrao_e_7301(monkeypatch):
    import importlib

    monkeypatch.delenv("MCP_PORTA", raising=False)
    from servidor_mcp import config as c

    assert importlib.reload(c).PORTA == 7301
    monkeypatch.setenv("MCP_PORTA", "7999")
    assert importlib.reload(c).PORTA == 7999
    monkeypatch.delenv("MCP_PORTA")
    importlib.reload(c)


def test_versao_do_protocolo_usada_nos_testes():
    assert PROTOCOLO == "2026-07-28"
