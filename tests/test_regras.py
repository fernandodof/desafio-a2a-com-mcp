"""Regras de negócio (dominio.py) e as tools de consulta e reserva pelo cliente HTTP."""

import json

import pytest
from conftest import chamar

from servidor_mcp import config
from servidor_mcp.dominio import Agenda, ErroDeRegra, versao_da_politica

SALAS = json.loads((config.DIR_DADOS / "salas.json").read_text(encoding="utf-8"))
RESERVAS = json.loads((config.DIR_DADOS / "reservas.json").read_text(encoding="utf-8"))
D = "2026-11-10T"  # dia sem reservas iniciais


def h(hora, fuso="-03:00"):
    return f"{D}{hora}:00{fuso}"


@pytest.fixture
def agenda():
    return Agenda(SALAS, RESERVAS)


def msg(agenda, sala, ini, fim):
    with pytest.raises(ErroDeRegra) as e:
        agenda.consultar(sala, ini, fim)
    return str(e.value)


JANELA = "Fora da janela de uso: a politica permite reservas entre 08:00 e 20:00"
DURACAO = "Duracao acima do limite: a politica permite no maximo 2 horas"
INTERVALO = "Intervalo invalido: fim deve ser posterior a inicio"


@pytest.mark.parametrize("ini,fim", [("07:59", "09:00"), ("19:00", "20:01")])
def test_fora_da_janela(agenda, ini, fim):
    assert msg(agenda, "sala-aquario", h(ini), h(fim)) == JANELA


@pytest.mark.parametrize("ini,fim", [("08:00", "09:00"), ("19:00", "20:00"), ("08:00", "10:00")])
def test_bordas_aceitas(agenda, ini, fim):
    assert agenda.consultar("sala-aquario", h(ini), h(fim))["livre"]


def test_duracao(agenda):
    assert msg(agenda, "sala-aquario", h("08:00"), h("10:01")) == DURACAO


def test_intervalo_invertido_e_vazio(agenda):
    assert msg(agenda, "sala-aquario", h("10:00"), h("09:00")) == INTERVALO
    assert msg(agenda, "sala-aquario", h("10:00"), h("10:00")) == INTERVALO


def test_virada_de_dia_fora_da_janela(agenda):
    assert msg(agenda, "sala-aquario", h("19:00"), "2026-11-11T00:00:00-03:00") == JANELA


def test_fusos_sao_convertidos(agenda):
    assert agenda.consultar("sala-aquario", h("11:00", "+00:00"), h("12:00", "+00:00"))["livre"]  # 08:00-09:00 em -03:00
    assert msg(agenda, "sala-aquario", h("10:59", "+00:00"), h("12:00", "+00:00")) == JANELA


def test_fuso_muda_o_dia_antes_da_janela(agenda):
    # 05:00 em +09:00 é 17:00 do dia anterior em -03:00: dentro da janela só se o dia for convertido.
    assert agenda.consultar("sala-aquario", "2026-11-11T05:00:00+09:00", "2026-11-11T06:00:00+09:00")["livre"]


def test_sala_inexistente(agenda):
    assert msg(agenda, "sala-delorean", h("09:00"), h("10:00")) == "Sala inexistente: sala-delorean"


@pytest.mark.parametrize("valor", [
    "amanha", "2026-11-10T09:00:00", "", "2026-13-40T09:00:00-03:00",
    "0001-01-01T00:00:00+05:00", "9999-12-31T23:00:00-12:00",
])
def test_data_sem_fuso_ou_invalida(agenda, valor):
    assert msg(agenda, "sala-aquario", valor, h("10:00")).startswith("Data invalida")


@pytest.mark.parametrize("nome", ["", "   ", "x" * 101])
def test_responsavel_invalido_nao_cria_reserva(agenda, nome):
    with pytest.raises(ErroDeRegra, match="Responsavel invalido"):
        agenda.reservar("sala-aquario", h("09:00"), h("10:00"), nome)
    assert len(agenda.reservas) == 2


def test_sobreposicao(agenda):
    g = "2026-11-03T"  # res-0001: sala-garagem 14:00-15:00
    def livre(i, f):
        return agenda.consultar("sala-garagem", f"{g}{i}:00-03:00", f"{g}{f}:00-03:00")["livre"]
    assert not livre("14:30", "15:30")  # parcial
    assert not livre("13:30", "14:30")  # parcial
    assert not livre("14:15", "14:45")  # contida
    assert not livre("13:30", "15:30")  # cobre
    assert livre("15:00", "16:00")  # adjacente
    assert livre("13:00", "14:00")  # adjacente
    assert agenda.consultar("sala-garagem", f"{g}14:30:00-03:00", f"{g}15:30:00-03:00")["conflitos"][0]["id"] == "res-0001"


def test_codigo_novo_unico_crescente_e_visivel(agenda):
    a = agenda.reservar("sala-aquario", h("09:00"), h("10:00"), "Doc")
    b = agenda.reservar("sala-aquario", h("10:00"), h("11:00"), "Doc")
    assert (a["id"], b["id"]) == ("res-0003", "res-0004")
    assert not agenda.consultar("sala-aquario", h("09:30"), h("10:30"))["livre"]


def test_conflito_nao_cria_reserva(agenda):
    agenda.reservar("sala-aquario", h("09:00"), h("10:00"), "Doc")
    with pytest.raises(ErroDeRegra):
        agenda.reservar("sala-aquario", h("09:30"), h("10:30"), "Marty")
    assert len(agenda.reservas) == 3


def test_politica_invalida_nao_cria_reserva(agenda):
    with pytest.raises(ErroDeRegra):
        agenda.reservar("sala-aquario", h("07:00"), h("08:00"), "Doc")
    assert len(agenda.reservas) == 2


def alt(agenda, sala, ini="09:00", fim="10:00"):
    return [s["id"] for s in agenda.alternativas(sala, h(ini), h(fim))]


def test_alternativas_ordem_empate_e_capacidade(agenda):
    assert alt(agenda, "sala-porao") == ["sala-fusca", "sala-garagem", "sala-mirante"]  # 12 empata: por id
    assert alt(agenda, "sala-aquario") == ["sala-porao", "sala-fusca", "sala-garagem"]  # maximo 3
    assert alt(agenda, "sala-garagem") == ["sala-fusca", "sala-mirante"]  # capacidade menor excluida


def test_alternativas_ignora_ocupadas_e_pode_ser_vazia(agenda):
    agenda.reservar("sala-mirante", h("09:00"), h("10:00"), "Doc")
    assert alt(agenda, "sala-mirante") == []
    assert alt(agenda, "sala-fusca") == ["sala-garagem"]
    agenda.reservar("sala-garagem", h("09:00"), h("10:00"), "Doc")
    assert alt(agenda, "sala-fusca") == []


def test_versao_da_politica():
    assert versao_da_politica((config.DIR_DADOS / "politica-de-uso.md").read_text(encoding="utf-8")) == "2026-11-01"


def tool(cliente, nome, **args):
    r = chamar(cliente, "tools/call", {"name": nome, "arguments": args}).json()["result"]
    return r


def test_http_reserva_livre(cliente):
    r = tool(cliente, "reservar_sala", sala="sala-aquario", inicio=h("09:00"), fim=h("10:00"), responsavel="Doc")
    assert r["isError"] is False and r["resultType"] == "complete"
    assert r["structuredContent"] == {
        "reserva": "res-0003", "reservado": True, "sala": "sala-aquario", "inicio": h("09:00"),
        "fim": h("10:00"), "responsavel": "Doc", "politica": "2026-11-01", "motivo": None,
    }
    assert json.loads(r["content"][0]["text"]) == r["structuredContent"]


def test_http_consulta_ve_reserva_nova_e_conflito_nao_reserva(cliente):
    args = dict(sala="sala-aquario", inicio=h("09:00"), fim=h("10:00"))
    tool(cliente, "reservar_sala", responsavel="Doc", **args)
    c = tool(cliente, "consultar_disponibilidade", **args)
    assert c["isError"] is False and c["structuredContent"]["livre"] is False
    assert c["structuredContent"]["conflitos"][0]["id"] == "res-0003"
    assert json.loads(c["content"][0]["text"]) == c["structuredContent"]
    r = tool(cliente, "reservar_sala", responsavel="Marty", **args)
    assert r["isError"] is True and r["content"][0]["text"].startswith("Conflito de horario")
    assert tool(cliente, "consultar_disponibilidade", **args)["structuredContent"]["conflitos"] == c["structuredContent"]["conflitos"]


@pytest.mark.parametrize("nome", ["consultar_disponibilidade", "reservar_sala"])
@pytest.mark.parametrize("sala,ini,fim,esperado", [
    ("sala-delorean", "09:00", "10:00", "Sala inexistente: sala-delorean"),
    ("sala-aquario", "07:00", "08:00", JANELA),
    ("sala-aquario", "09:00", "12:00", DURACAO),
    ("sala-aquario", "10:00", "09:00", INTERVALO),
])
def test_http_erros_com_mensagem_exata(cliente, nome, sala, ini, fim, esperado):
    r = tool(cliente, nome, sala=sala, inicio=h(ini), fim=h(fim), **({"responsavel": "Doc"} if nome == "reservar_sala" else {}))
    assert r["isError"] is True
    assert r["content"][0]["text"] == esperado


def test_http_data_invalida_e_erro_claro(cliente):
    r = tool(cliente, "consultar_disponibilidade", sala="sala-aquario", inicio="amanha", fim="depois")
    assert r["isError"] is True and r["content"][0]["text"].startswith("Data invalida")


def test_data_extrema_e_responsavel_vazio_pelo_cliente_http_trazem_a_mensagem(cliente):
    extrema = chamar(cliente, "tools/call", {"name": "consultar_disponibilidade", "arguments": {
        "sala": "sala-aquario", "inicio": "0001-01-01T00:00:00+05:00", "fim": "0001-01-01T01:00:00+05:00"}})
    vazio = chamar(cliente, "tools/call", {"name": "reservar_sala", "arguments": {
        "sala": "sala-aquario", "inicio": "2026-11-10T09:00:00-03:00", "fim": "2026-11-10T10:00:00-03:00",
        "responsavel": " "}})

    for resposta, inicio in ((extrema, "Data invalida"), (vazio, "Responsavel invalido")):
        corpo = resposta.json()["result"]
        assert corpo["isError"] is True and corpo["content"][0]["text"].startswith(inicio)
