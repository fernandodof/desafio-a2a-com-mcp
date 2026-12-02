"""Log do stderr, limites do middleware e configuração."""

import asyncio
import importlib

import pytest

from servidor_mcp import config
from servidor_mcp.registro import LIMITE_DO_CAMPO, LIMITE_DO_CORPO, RegistroDeRequests, descrever


def corpo(**campos):
    import json

    return json.dumps({"jsonrpc": "2.0", **campos}).encode()


def test_quebra_de_linha_no_metodo_nao_forja_linha_de_log():
    linha = descrever(corpo(id=1, method="tools/list\nFORGED", params={}))

    assert "\n" not in linha and "\r" not in linha


def test_quebra_de_linha_no_traceparent_nao_forja_linha_de_log():
    linha = descrever(corpo(id=1, method="m", params={"_meta": {"traceparent": "00-x\r\n[mcp] FORGED"}}))

    assert "\n" not in linha and "\r" not in linha


def test_campo_enorme_e_truncado():
    linha = descrever(corpo(id=1, method="x" * 100_000, params={}))

    assert len(linha) < 4 * LIMITE_DO_CAMPO


@pytest.mark.parametrize("valor", [{"a": 1}, 7, ["00-x"], None, ""])
def test_traceparent_que_nao_e_texto_vira_hifen(valor):
    linha = descrever(corpo(id=1, method="m", params={"_meta": {"traceparent": valor}}))

    assert linha.endswith("traceparent=-")


def test_id_estranho_e_registrado_em_uma_linha():
    linha = descrever(corpo(id="a\nb", method="m", params={}))

    assert "\n" not in linha


def chamar_asgi(mensagens):
    chamadas, enviadas = [], []
    fila = iter(mensagens)

    async def app(scope, receive, send):
        chamadas.append(scope)

    async def receive():
        return next(fila)

    async def send(mensagem):
        enviadas.append(mensagem)

    registro = RegistroDeRequests(app, saida=__import__("io").StringIO())
    asyncio.run(registro({"type": "http", "method": "POST"}, receive, send))
    return chamadas, enviadas


def test_desconexao_no_meio_do_corpo_nao_chama_o_app():
    chamadas, _ = chamar_asgi([
        {"type": "http.request", "body": b'{"jsonrpc"', "more_body": True},
        {"type": "http.disconnect"},
    ])

    assert chamadas == []


def test_corpo_acima_do_limite_recebe_413_sem_chamar_o_app():
    chamadas, enviadas = chamar_asgi([
        {"type": "http.request", "body": b"x" * (LIMITE_DO_CORPO + 1), "more_body": False},
    ])

    assert chamadas == []
    assert enviadas[0]["status"] == 413


def test_corpo_em_varios_pedacos_chega_inteiro_ao_app():
    recebido = []

    async def app(scope, receive, send):
        recebido.append((await receive())["body"])

    fila = iter([
        {"type": "http.request", "body": b"ab", "more_body": True},
        {"type": "http.request", "body": b"cd", "more_body": False},
    ])

    async def receive():
        return next(fila)

    asyncio.run(RegistroDeRequests(app, saida=__import__("io").StringIO())(
        {"type": "http", "method": "POST"}, receive, None))

    assert recebido == [b"abcd"]


def test_host_so_escuta_no_loopback():
    assert config.HOST == "127.0.0.1"


def test_porta_padrao_e_7301():
    assert config.ler_porta(None) == 7301
    assert config.ler_porta("") == 7301


def test_porta_por_variavel_de_ambiente():
    assert config.ler_porta("7999") == 7999


@pytest.mark.parametrize("valor", ["abc", "0", "65536", "-1", "7301.5"])
def test_porta_invalida_para_com_mensagem_clara(valor):
    with pytest.raises(SystemExit, match="MCP_PORTA inválida"):
        config.ler_porta(valor)


@pytest.fixture
def recarregar_config():
    yield lambda: importlib.reload(config)
    importlib.reload(config)


def test_dir_dados_por_variavel_de_ambiente(monkeypatch, tmp_path, recarregar_config):
    monkeypatch.setenv("DIR_DADOS", str(tmp_path))

    assert recarregar_config().DIR_DADOS == tmp_path


def test_dir_dados_padrao_e_o_do_repositorio(monkeypatch, recarregar_config):
    monkeypatch.delenv("DIR_DADOS", raising=False)

    assert recarregar_config().DIR_DADOS == config.RAIZ / "dados"
    assert (config.RAIZ / "dados" / "salas.json").exists()
