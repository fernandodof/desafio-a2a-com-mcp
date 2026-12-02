"""MRTR da reserva: conflito, input_required, requestState selado e retry."""

import json
import time
from types import SimpleNamespace

import pytest
from mcp.shared.exceptions import MCPError
from conftest import SEGREDO, chamar, meta
from starlette.testclient import TestClient

from servidor_mcp import config
from servidor_mcp.app import CHAVE_ESCOLHA, criar_servidor, estado_selado

D = "2026-11-10T"


def h(hora):
    return f"{D}{hora}:00-03:00"


def reservar(cliente, sala="sala-garagem", ini="09:00", fim="10:00", resp="Doc", **kw):
    args = {"sala": sala, "inicio": h(ini), "fim": h(fim), "responsavel": resp}
    return chamar(cliente, "tools/call", {"name": "reservar_sala", "arguments": args}, **kw)


def retomar(cliente, entrada, resposta, id_=2, **kw):
    """Retry com os mesmos arguments, id novo e o requestState ecoado."""
    r = entrada["result"]
    args = kw.pop("arguments", entrada["args"])
    params = {"name": kw.pop("nome", "reservar_sala"), "arguments": args,
              "inputResponses": {kw.pop("chave", CHAVE_ESCOLHA): resposta}, "requestState": kw.pop("estado", r["requestState"])}
    return chamar(cliente, "tools/call", params, id_=id_, **kw)


def pausar(cliente, ocupante_em="sala-garagem", pedido="sala-garagem", ini="09:00", fim="10:00", resp="Marty", **kw):
    """Ocupa uma sala e pede a mesma em conflito: devolve a resposta input_required."""
    reservar(cliente, ocupante_em, ini, fim, "Doc")
    resposta = reservar(cliente, pedido, ini, fim, resp, **kw)
    return {"result": resposta.json().get("result"), "http": resposta,
            "args": {"sala": pedido, "inicio": h(ini), "fim": h(fim), "responsavel": resp}}


def aceitar(sala):
    return {"action": "accept", "content": {"sala": sala}}


def disponibilidade(cliente, sala, ini="09:00", fim="10:00"):
    r = chamar(cliente, "tools/call", {"name": "consultar_disponibilidade", "arguments": {"sala": sala, "inicio": h(ini), "fim": h(fim)}})
    return r.json()["result"]["structuredContent"]


def test_conflito_pede_escolha_na_ordem_das_alternativas(cliente):
    p = pausar(cliente)
    r = p["result"]

    assert r["resultType"] == "input_required" and r["requestState"]
    (pedido,) = r["inputRequests"].values()
    assert pedido["method"] == "elicitation/create" and pedido["params"]["mode"] == "form"
    esquema = pedido["params"]["requestedSchema"]
    assert esquema["properties"]["sala"]["enum"] == ["sala-fusca", "sala-mirante"] and esquema["required"] == ["sala"]
    assert "Marty" not in r["requestState"]  # selado: não é legível


def test_retry_conclui_na_sala_escolhida_com_id_diferente(cliente):
    p = pausar(cliente)

    resposta = retomar(cliente, p, aceitar("sala-mirante"), id_=99)

    assert resposta.json()["id"] == 99
    r = resposta.json()["result"]
    assert r["resultType"] == "complete" and r["isError"] is False
    dados = r["structuredContent"]
    assert dados["reservado"] is True and dados["sala"] == "sala-mirante" and dados["responsavel"] == "Marty"
    assert (dados["inicio"], dados["fim"], dados["politica"], dados["motivo"]) == (h("09:00"), h("10:00"), "2026-11-01", None)
    assert disponibilidade(cliente, "sala-mirante")["conflitos"][0]["id"] == dados["reserva"]
    assert len(disponibilidade(cliente, "sala-garagem")["conflitos"]) == 1  # só a do ocupante


def test_uma_alternativa(cliente):
    reservar(cliente, "sala-mirante", resp="Doc")
    p = pausar(cliente, ocupante_em="sala-fusca", pedido="sala-fusca")

    (pedido,) = p["result"]["inputRequests"].values()
    assert pedido["params"]["requestedSchema"]["properties"]["sala"]["enum"] == ["sala-garagem"]


def test_sem_alternativa_e_erro_sem_estado(cliente):
    p = pausar(cliente, ocupante_em="sala-mirante", pedido="sala-mirante")

    r = p["result"]
    assert r["isError"] is True and r["content"][0]["text"] == "Sem alternativas disponiveis no intervalo"
    assert "requestState" not in r and "inputRequests" not in r


def test_sem_elicitation_e_32021_http_400(cliente):
    reservar(cliente)
    resposta = reservar(cliente, meta_do_pedido=meta(**{"io.modelcontextprotocol/clientCapabilities": {}}))

    assert resposta.status_code == 400
    erro = resposta.json()["error"]
    assert erro["code"] == -32021 and erro["data"] == {"requiredCapabilities": {"elicitation": {"form": {}}}}


def test_sem_elicitation_e_sem_alternativa_continua_sendo_erro_de_execucao(cliente):
    reservar(cliente, "sala-mirante")
    resposta = reservar(cliente, "sala-mirante", meta_do_pedido=meta(**{"io.modelcontextprotocol/clientCapabilities": {}}))

    assert resposta.status_code == 200 and resposta.json()["result"]["isError"] is True


def test_estado_adulterado_em_um_caractere_e_32602(cliente):
    p = pausar(cliente)
    estado = p["result"]["requestState"]
    troca = "A" if estado[-5] != "A" else "B"

    resposta = retomar(cliente, p, aceitar("sala-fusca"), estado=estado[:-5] + troca + estado[-4:])

    assert resposta.json()["error"]["code"] == -32602
    assert disponibilidade(cliente, "sala-fusca")["livre"] is True


def test_estado_em_outra_tool_e_de_outro_pedido_e_32602(cliente):
    p = pausar(cliente)
    outra_tool = retomar(cliente, p, aceitar("sala-fusca"), nome="consultar_disponibilidade",
                         arguments={"sala": "sala-garagem", "inicio": h("09:00"), "fim": h("10:00")})
    outro_pedido = pausar(cliente, ocupante_em="sala-fusca", pedido="sala-fusca", ini="11:00", fim="12:00")
    misturado = retomar(cliente, p, aceitar("sala-mirante"), estado=outro_pedido["result"]["requestState"])

    assert outra_tool.json()["error"]["code"] == -32602
    assert misturado.json()["error"]["code"] == -32602
    assert disponibilidade(cliente, "sala-mirante")["livre"] is True


def test_argumentos_adulterados_no_retry_nao_viram_reserva(cliente):
    p = pausar(cliente)
    falsos = {**p["args"], "inicio": h("13:00"), "fim": h("14:00"), "responsavel": "Biff"}

    resposta = retomar(cliente, p, aceitar("sala-fusca"), arguments=falsos)

    assert resposta.json()["error"]["code"] == -32602
    assert disponibilidade(cliente, "sala-fusca", "13:00", "14:00")["livre"] is True
    assert disponibilidade(cliente, "sala-fusca")["livre"] is True


@pytest.mark.parametrize("resposta", [aceitar("sala-porao"), {"action": "accept", "content": {}}, {"action": "accept"}])
def test_escolha_fora_do_enum_ou_ausente_nao_reserva(cliente, resposta):
    p = pausar(cliente)

    r = retomar(cliente, p, resposta).json()["result"]

    assert r["isError"] is True and "sala-fusca, sala-mirante" in r["content"][0]["text"]
    for sala in ("sala-fusca", "sala-mirante", "sala-porao"):
        assert disponibilidade(cliente, sala)["livre"] is True


def test_chave_diferente_ou_sem_input_responses_e_32602(cliente):
    p = pausar(cliente)
    chave_errada = retomar(cliente, p, aceitar("sala-fusca"), chave="outra")
    sem_respostas = chamar(cliente, "tools/call", {"name": "reservar_sala", "arguments": p["args"], "requestState": p["result"]["requestState"]})

    assert chave_errada.json()["error"]["code"] == -32602 and CHAVE_ESCOLHA in chave_errada.json()["error"]["message"]
    assert sem_respostas.json()["error"]["code"] == -32602
    assert disponibilidade(cliente, "sala-fusca")["livre"] is True


@pytest.mark.parametrize("acao,motivo", [("decline", "recusado"), ("cancel", "cancelado")])
def test_recusa_e_cancelamento_concluem_sem_reservar(cliente, acao, motivo):
    p = pausar(cliente)

    r = retomar(cliente, p, {"action": acao}).json()["result"]

    assert r["resultType"] == "complete" and not r.get("isError")
    assert r["structuredContent"]["reservado"] is False and r["structuredContent"]["motivo"] == motivo
    assert disponibilidade(cliente, "sala-fusca")["livre"] is True and disponibilidade(cliente, "sala-mirante")["livre"] is True


def test_sala_escolhida_ocupada_durante_a_pausa_e_erro_claro(cliente):
    p = pausar(cliente)
    reservar(cliente, "sala-fusca", resp="Biff")

    r = retomar(cliente, p, aceitar("sala-fusca")).json()["result"]

    assert r["isError"] is True and r["content"][0]["text"].startswith("Conflito de horario")


def test_duas_pausas_intercaladas_concluem_cada_uma_com_a_sua_reserva(cliente):
    a = pausar(cliente, resp="Marty")
    b = pausar(cliente, ocupante_em="sala-garagem", pedido="sala-garagem", ini="11:00", fim="12:00", resp="Jennifer")

    rb = retomar(cliente, b, aceitar("sala-mirante")).json()["result"]["structuredContent"]
    ra = retomar(cliente, a, aceitar("sala-fusca")).json()["result"]["structuredContent"]

    assert (ra["sala"], ra["inicio"], ra["responsavel"]) == ("sala-fusca", h("09:00"), "Marty")
    assert (rb["sala"], rb["inicio"], rb["responsavel"]) == ("sala-mirante", h("11:00"), "Jennifer")


def test_reinicio_o_estado_de_um_servidor_vale_no_outro_com_o_mesmo_segredo():
    def servidor(segredo):
        return TestClient(criar_servidor(segredo).streamable_http_app(), base_url="http://127.0.0.1:7301")

    with servidor(SEGREDO) as antes:
        p = pausar(antes)
    with servidor(SEGREDO) as depois:  # processo novo, agenda nova: o ocupante se perdeu
        reservar(depois, "sala-garagem", resp="Doc")
        r = retomar(depois, p, aceitar("sala-fusca")).json()["result"]
        assert r["structuredContent"]["sala"] == "sala-fusca"
    with servidor("outro-segredo-" + "y" * 32) as outro:
        assert retomar(outro, p, aceitar("sala-fusca")).json()["error"]["code"] == -32602


def test_estado_vale_ate_o_piso_do_ttl_e_expira_depois(cliente, monkeypatch):
    from mcp.server import request_state

    p = pausar(cliente)
    relogio = lambda segundos: SimpleNamespace(time=lambda: time.time() + segundos)

    monkeypatch.setattr(request_state, "time", relogio(290))  # menos de 5 min: o enunciado exige que ainda valha
    assert retomar(cliente, p, aceitar("sala-fusca")).json()["result"]["structuredContent"]["sala"] == "sala-fusca"

    monkeypatch.setattr(request_state, "time", relogio(901))  # TTL é 900 s
    assert retomar(cliente, p, aceitar("sala-fusca")).json()["error"]["code"] == -32602


def test_estado_selado_de_outro_formato_e_32602_no_retry(cliente, monkeypatch):
    # O selo é do SDK e vale para qualquer texto: o estado ruim sai do próprio servidor, selado de verdade.
    from servidor_mcp import app

    monkeypatch.setattr(app, "json", SimpleNamespace(dumps=lambda *a, **k: '{"sala": "x"}', loads=json.loads))
    p = pausar(cliente)
    monkeypatch.undo()

    r = retomar(cliente, p, aceitar("sala-fusca")).json()

    assert r["error"]["code"] == -32602
    assert disponibilidade(cliente, "sala-fusca")["livre"] is True


def test_estado_selado_de_outro_formato_e_32602_na_funcao():
    # Um estado que passa pelo selo mas não é o nosso JSON: o handler tem de recusar.
    base = {"sala": "a", "inicio": "b", "fim": "c", "responsavel": "d"}
    for ruim in ("nao-json", "[]", json.dumps({"sala": "x"}), json.dumps({**base, "alternativas": "sala-x"}),
                 json.dumps({**base, "alternativas": [1]}), json.dumps({**base, "inicio": 5, "alternativas": []})):
        with pytest.raises(MCPError) as e:
            estado_selado(ruim)
        assert e.value.error.code == -32602
    assert estado_selado(json.dumps({**base, "alternativas": ["x"]}))["alternativas"] == ["x"]


@pytest.mark.parametrize("segredo", [None, "", "   ", "abc123xyz", "x" * 31])
def test_segredo_ausente_ou_curto_impede_o_servidor_sem_vazar_o_valor(segredo):
    with pytest.raises(SystemExit) as e:
        criar_servidor(segredo)

    assert "REQUEST_STATE_SECRET" in str(e.value)
    assert ("ausente" in str(e.value)) == (not (segredo or "").strip())
    if segredo and segredo.strip():
        assert segredo not in str(e.value)


def test_segredo_de_32_bytes_e_aceito_como_esta():
    assert config.ler_segredo("x" * 32) == "x" * 32
