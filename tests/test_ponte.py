"""A ponte (T7): o input_required do MCP vira INPUT_REQUIRED e a continuação ecoa o requestState.

Agente real contra servidor MCP real, JSON-RPC como o validador (sem A2A-Version).
"""

import io
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest
from a2a.server.tasks import InMemoryTaskStore
from conftest import SEGREDO, subir
from mcp.server import request_state

from agente_salas.cliente_mcp import ClienteMcp, ErroMcp
from agente_salas.servidor_a2a import criar_app
from servidor_mcp.app import criar_servidor
from servidor_mcp.registro import RegistroDeRequests

TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"
TP = f"00-{TRACE}-00f067aa0ba902b7-01"
OUTRO_TP = "00-11111111111111111111111111111111-00f067aa0ba902b7-01"
H = lambda hora: f"2026-11-10T{hora}:00-03:00"  # noqa: E731
LINHA = "alternativas: sala-fusca, sala-mirante"
INPUT = "TASK_STATE_INPUT_REQUIRED"
PEDIDO = f"reservar sala=sala-garagem inicio={H('14:00')} fim={H('15:00')} responsavel="
ARGS = {"sala": "sala-garagem", "inicio": H("14:00"), "fim": H("15:00")}


class Espia(ClienteMcp):
    """ClienteMcp que guarda o que o servidor devolveu em cada tools/call; opcionalmente atrasa o retry."""

    def __init__(self, url, atraso=0):
        super().__init__(url)
        self.resultados, self.atraso = [], atraso

    def chamar_tool(self, *a, **k):
        if k.get("input_responses") and self.atraso:
            time.sleep(self.atraso)
        self.resultados.append(super().chamar_tool(*a, **k))
        return self.resultados[-1]


class Ponte:
    def __init__(self, base, servidor, espia, respostas):
        self.base, self.servidor, self.espia, self.respostas = base, servidor, espia, respostas

    def rpc(self, metodo, params, tp=None):
        r = httpx.post(f"{self.base}/a2a", json={"jsonrpc": "2.0", "id": "1", "method": metodo, "params": params},
                       headers={"traceparent": tp} if tp else {}, timeout=30)
        self.respostas.append(r.text)  # tudo que o agente devolve ao cliente A2A entra na varredura de vazamento
        return r.json()

    def enviar(self, texto, task_id=None, tp=None):
        m = {"messageId": f"m-{time.monotonic_ns()}", "role": "ROLE_USER", "parts": [{"text": texto}]}
        if task_id:
            m["taskId"] = task_id
        r = self.rpc("SendMessage", {"message": m}, tp)
        if "error" in r:
            return r["error"]
        return r["result"].get("task") or r["result"]

    def get(self, task_id):
        return self.rpc("GetTask", {"id": task_id})["result"]

    def pausar(self, quem="Marty", tp=None, ocupar=True):
        """Ocupa a sala-garagem e pede a mesma: a Task pausa. Devolve a Task e o requestState que o servidor mandou."""
        if ocupar:
            self.enviar(PEDIDO + "Doc", tp=tp)
        t = self.enviar(PEDIDO + quem, tp=tp)
        assert t["status"]["state"] == INPUT
        return t, [r for r in self.espia.resultados if r["resultType"] == "input_required"][-1]["requestState"]

    def chamadas(self, retry=None):
        """tools/call recebidos pelo servidor MCP (só os retries, ou só os pedidos iniciais)."""
        cs = [r.corpo for r in self.servidor.recebidos if r.corpo["method"] == "tools/call"]
        return [c for c in cs if retry is None or ("requestState" in c["params"]) == retry]

    def vazou(self, estado):
        meio = len(estado) // 2
        return [r for r in self.respostas if estado in r or estado[meio - 10:meio + 10] in r]


def montar(servidor, espia, store=None):
    respostas = []
    with subir(criar_app(7300, servidor.url, store or InMemoryTaskStore(), espia)) as porta:
        yield Ponte(f"http://127.0.0.1:{porta}", servidor, espia, respostas)


@pytest.fixture
def ponte(servidor):
    yield from montar(servidor, Espia(servidor.url))


def mensagem(t):
    return t["status"]["message"]["parts"][0]["text"]


def reserva(t):
    (a,) = t["artifacts"]
    assert a["name"] == "reserva"
    return json.loads(a["parts"][0]["text"])


def ocupada(servidor, sala):
    """Reserva direto no MCP, por fora do agente."""
    c = ClienteMcp(servidor.url)
    assert c.chamar_tool("reservar_sala", {**ARGS, "sala": sala, "responsavel": "Outro"})["resultType"] == "complete"


def test_conflito_pausa_com_a_linha_exata_na_ordem_do_enum(ponte):
    t, _ = ponte.pausar()
    assert mensagem(t) == LINHA and len(t["status"]["message"]["parts"]) == 1
    (pedido,) = [r for r in ponte.espia.resultados if r["resultType"] == "input_required"][-1]["inputRequests"].values()
    assert pedido["params"]["requestedSchema"]["properties"]["sala"]["enum"] == ["sala-fusca", "sala-mirante"]
    g = ponte.get(t["id"])
    assert g["status"]["state"] == INPUT and mensagem(g) == LINHA and "artifacts" not in g or not g["artifacts"]


def test_escolha_valida_conclui_na_sala_escolhida_e_ecoa_o_estado_com_id_novo(ponte):
    t, estado = ponte.pausar("Marty", TP)
    f = ponte.enviar("escolha=sala-mirante", t["id"])
    assert f["status"]["state"] == "TASK_STATE_COMPLETED"
    r = reserva(f)
    assert (r["sala"], r["inicio"], r["fim"], r["responsavel"], r["politica"]) == ("sala-mirante", H("14:00"), H("15:00"), "Marty", "2026-11-01")
    assert list(r) == ["reserva", "sala", "inicio", "fim", "responsavel", "politica"]
    inicial, retry = ponte.chamadas(False)[-1], ponte.chamadas(True)[-1]
    chave = next(iter(ponte.espia.resultados[-2]["inputRequests"]))
    assert retry["id"] != inicial["id"]
    assert retry["params"]["inputResponses"] == {chave: {"action": "accept", "content": {"sala": "sala-mirante"}}}
    assert retry["params"]["requestState"] == estado  # byte a byte (inclusive espaços nas pontas, se houvesse)
    assert retry["params"]["arguments"] == {**ARGS, "responsavel": "Marty"}
    # a reserva existe no servidor: pedir sala-mirante de novo no mesmo horário conflita
    assert ClienteMcp(ponte.servidor.url).chamar_tool("reservar_sala", {**ARGS, "sala": "sala-mirante", "responsavel": "X"})["isError"] is True  # sem alternativa livre, o servidor recusa


def test_recusar_cancela_a_task_sem_reservar_nada(ponte):
    t, estado = ponte.pausar()
    f = ponte.enviar("escolha=recusar", t["id"])
    assert f["status"]["state"] == "TASK_STATE_CANCELED" and mensagem(f) == "Reserva recusada: nenhuma sala foi reservada."
    assert ponte.chamadas(True)[-1]["params"]["inputResponses"] == {next(iter(ponte.chamadas(True)[-1]["params"]["inputResponses"])): {"action": "decline"}}
    assert ponte.chamadas(True)[-1]["params"]["requestState"] == estado
    for sala in ("sala-fusca", "sala-mirante"):
        ocupada(ponte.servidor, sala)  # as duas continuam livres
    assert ponte.enviar("escolha=sala-fusca", t["id"])["code"] == -32004


@pytest.mark.parametrize("texto", ["escolha=sala-aquario", "sala-fusca", "escolha=", "escolha= sala-fusca", "oi", "escolha=sala-fusca sala-mirante"])
def test_escolha_invalida_mantem_a_pausa_sem_chamar_o_mcp(ponte, texto):
    t, _ = ponte.pausar()
    antes = len(ponte.servidor.recebidos)
    r = ponte.enviar(texto, t["id"])
    assert r["status"]["state"] == INPUT and mensagem(r) == LINHA
    assert len(ponte.servidor.recebidos) == antes  # nenhum request ao MCP
    assert ponte.get(t["id"])["status"]["state"] == INPUT
    f = ponte.enviar("escolha=sala-fusca", t["id"])  # a pausa seguiu valendo
    assert f["status"]["state"] == "TASK_STATE_COMPLETED" and reserva(f)["sala"] == "sala-fusca"


def test_continuacao_em_task_terminal_e_em_task_inexistente_sao_recusadas(ponte):
    t, _ = ponte.pausar()
    ponte.enviar("escolha=sala-fusca", t["id"])
    antes = len(ponte.servidor.recebidos)
    assert ponte.enviar("escolha=sala-mirante", t["id"])["code"] == -32004
    assert ponte.enviar("escolha=sala-mirante", "task-que-nao-existe")["code"] == -32001
    assert len(ponte.servidor.recebidos) == antes


def test_continuacao_sem_estado_e_recusada_sem_chamar_o_mcp(servidor):
    store = InMemoryTaskStore()  # o store é compartilhado; o agente B nunca viu a pausa (como depois de um restart)
    for a in montar(servidor, Espia(servidor.url), store):
        t, _ = a.pausar()
        for b in montar(servidor, Espia(servidor.url), store):
            antes = len(servidor.recebidos)
            r = b.enviar("escolha=sala-fusca", t["id"])
            assert r["status"]["state"] == "TASK_STATE_FAILED" and "não está aguardando uma escolha" in mensagem(r)
            assert len(servidor.recebidos) == antes


def test_nada_do_requeststate_volta_ao_cliente_a2a_nem_ao_log(ponte, caplog):
    caplog.set_level(logging.DEBUG)
    t, estado = ponte.pausar("Marty", TP)
    ponte.get(t["id"])
    ponte.enviar("escolha=sala-aquario", t["id"])
    ponte.get(t["id"])
    httpx.get(f"{ponte.base}/.well-known/agent-card.json")
    ponte.rpc("GetTask", {"id": "nao-existe"})
    f = ponte.enviar("escolha=sala-fusca", t["id"], OUTRO_TP)
    ponte.get(t["id"])
    ponte.enviar("escolha=sala-fusca", t["id"])  # erro -32004
    assert f["status"]["state"] == "TASK_STATE_COMPLETED" and len(ponte.respostas) >= 7
    assert len(estado) > 50 and ponte.vazou(estado) == []
    assert estado[len(estado) // 2 - 10:len(estado) // 2 + 10] not in caplog.text and estado not in caplog.text


@pytest.mark.parametrize("pedaco", ["tudo", "metade", "assinatura"])
def test_estado_ecoado_em_erro_do_mcp_nao_vai_ao_cliente_nem_ao_log(servidor, caplog, pedaco):
    class Eco(Espia):
        def chamar_tool(self, nome, args, **k):
            if k.get("request_state"):
                e = k["request_state"]
                eco = {"tudo": e, "metade": e[: len(e) // 2], "assinatura": e[-40:]}[pedaco]
                raise ErroMcp(-32602, f"estado ruim: {eco}")
            return super().chamar_tool(nome, args, **k)

    for a in montar(servidor, Eco(servidor.url)):
        t, estado = a.pausar()
        f = a.enviar("escolha=sala-fusca", t["id"])
        assert f["status"]["state"] == "TASK_STATE_FAILED"
        assert mensagem(f) == "Falha ao falar com o servidor MCP (código -32602)."
        assert a.vazou(estado) == [] and "estado ruim" not in json.dumps(f)
        assert estado[-40:] not in caplog.text and estado[: len(estado) // 2] not in caplog.text and "estado ruim" not in caplog.text


@pytest.mark.parametrize("primeiro", ["a", "b"])
def test_duas_tasks_pausadas_continuadas_em_qualquer_ordem(ponte, primeiro):
    a, estado_a = ponte.pausar("Marty")
    b, estado_b = ponte.pausar("Biff", ocupar=False)
    assert estado_a != estado_b and mensagem(a) == mensagem(b) == LINHA
    passos = {"a": (a, estado_a, "sala-mirante"), "b": (b, estado_b, "sala-fusca")}
    feitas = {}
    for chave in (primeiro, "b" if primeiro == "a" else "a"):
        task, estado, sala = passos[chave]
        feitas[chave] = ponte.enviar(f"escolha={sala}", task["id"])
        assert ponte.chamadas(True)[-1]["params"]["requestState"] == estado
    ra, rb = reserva(feitas["a"]), reserva(feitas["b"])
    assert (ra["sala"], ra["responsavel"], rb["sala"], rb["responsavel"]) == ("sala-mirante", "Marty", "sala-fusca", "Biff")
    assert ra["reserva"] != rb["reserva"]


def test_duas_continuacoes_simultaneas_da_mesma_task_chamam_o_mcp_uma_vez(servidor):
    for a in montar(servidor, Espia(servidor.url, atraso=0.5)):
        t, _ = a.pausar()
        with ThreadPoolExecutor(2) as ex:
            rs = list(ex.map(lambda sala: a.enviar(f"escolha={sala}", t["id"]), ["sala-fusca", "sala-mirante"]))
        assert len(a.chamadas(True)) == 1
        estados = sorted(r.get("status", {}).get("state", "erro") for r in rs)
        assert estados in (["TASK_STATE_COMPLETED", "erro"], ["TASK_STATE_COMPLETED", "TASK_STATE_COMPLETED"])
        assert a.get(t["id"])["status"]["state"] == "TASK_STATE_COMPLETED"


def test_cancel_task_pausada_apaga_o_estado_e_cancela(servidor):
    for a in montar(servidor, Espia(servidor.url)):
        t, _ = a.pausar()
        c = a.rpc("CancelTask", {"id": t["id"]})["result"]
        assert c["status"]["state"] == "TASK_STATE_CANCELED"
        antes = len(servidor.recebidos)
        assert a.enviar("escolha=sala-fusca", t["id"])["code"] == -32004
        assert len(servidor.recebidos) == antes


def test_executor_apaga_a_pausa_ao_fim_da_task_e_no_cancel(servidor):
    from agente_salas.servidor_a2a import ExecutorDeReservas
    guardados = []
    original = ExecutorDeReservas.__init__

    def espiar(self, cliente):
        original(self, cliente)
        guardados.append(self)

    ExecutorDeReservas.__init__ = espiar
    try:
        for a in montar(servidor, Espia(servidor.url)):
            (ex,) = guardados
            t1, _ = a.pausar("A")
            t2, _ = a.pausar("B", ocupar=False)
            t3, _ = a.pausar("C", ocupar=False)
            assert set(ex.pausas) == {t1["id"], t2["id"], t3["id"]}
            a.enviar("escolha=sala-fusca", t1["id"])
            a.enviar("escolha=recusar", t2["id"])
            a.rpc("CancelTask", {"id": t3["id"]})
            assert ex.pausas == {}
            t4, _ = a.pausar("D", ocupar=False)
            ocupada(servidor, "sala-mirante")
            a.enviar("escolha=sala-mirante", t4["id"])  # FAILED por conflito: também limpa
            assert ex.pausas == {}
    finally:
        ExecutorDeReservas.__init__ = original


def test_sala_escolhida_ocupada_durante_a_pausa_falha_com_a_mensagem_da_tool(ponte):
    t, _ = ponte.pausar()
    ocupada(ponte.servidor, "sala-fusca")
    f = ponte.enviar("escolha=sala-fusca", t["id"])
    assert f["status"]["state"] == "TASK_STATE_FAILED"
    assert mensagem(f) == "Conflito de horario: a sala sala-fusca ja esta reservada nesse intervalo"
    assert not f.get("artifacts")


def test_estado_expirado_falha_claro_sem_vazar(ponte, monkeypatch):
    t, estado = ponte.pausar()
    monkeypatch.setattr(request_state, "time", SimpleNamespace(time=lambda: time.time() + 901))
    f = ponte.enviar("escolha=sala-fusca", t["id"])
    assert f["status"]["state"] == "TASK_STATE_FAILED" and mensagem(f) == "Falha ao falar com o servidor MCP (código -32602)."
    assert ponte.vazou(estado) == [] and "Traceback" not in json.dumps(f)


def test_mesma_pausa_duas_vezes_mesma_mensagem_byte_a_byte(ponte):
    ponte.enviar(PEDIDO + "Doc")
    a = ponte.enviar(PEDIDO + "Marty")
    b = ponte.enviar(PEDIDO + "Biff")
    assert a["id"] != b["id"] and mensagem(a).encode() == mensagem(b).encode() == LINHA.encode()


def test_traceparent_da_task_vai_em_todos_os_requests_mcp_inclusive_o_retry(ponte):
    t, _ = ponte.pausar("Marty", TP)
    ponte.enviar("escolha=sala-fusca", t["id"], OUTRO_TP)  # a continuação traz outro: vale o da Task
    mcp = [r.corpo for r in ponte.servidor.recebidos][3:]  # depois da reserva do ocupante
    assert [c["method"] for c in mcp] == ["resources/read", "tools/call", "resources/read", "tools/call"]
    for c in mcp:
        assert re.fullmatch(rf"00-{TRACE}-[0-9a-f]{{16}}-01", c["params"]["_meta"]["traceparent"])


def test_servidor_mcp_fora_do_ar_na_continuacao_falha_sem_traceback():
    mcp = subir(RegistroDeRequests(criar_servidor(SEGREDO).streamable_http_app(), saida=io.StringIO()))
    with mcp as porta:
        url = f"http://127.0.0.1:{porta}/mcp"
        servidor = SimpleNamespace(url=url, recebidos=[])
        for a in montar(servidor, Espia(url)):
            t, _ = a.pausar()
            mcp.__exit__(None, None, None)  # derruba o MCP entre a pausa e a continuação
            f = a.enviar("escolha=sala-fusca", t["id"])
            assert f["status"]["state"] == "TASK_STATE_FAILED"
            assert mensagem(f) == "Servidor MCP indisponível ou com resposta inválida."
            assert str(porta) not in json.dumps(f) and "Traceback" not in json.dumps(f)


@pytest.fixture
def executores(monkeypatch):
    """Os ExecutorDeReservas criados durante o teste, para olhar o dict de pausas."""
    from agente_salas.servidor_a2a import ExecutorDeReservas
    criados, original = [], ExecutorDeReservas.__init__

    def espiar(self, cliente):
        original(self, cliente)
        criados.append(self)

    monkeypatch.setattr(ExecutorDeReservas, "__init__", espiar)
    return criados


def test_repr_da_pausa_nao_mostra_o_request_state(servidor, executores):
    for a in montar(servidor, Espia(servidor.url)):
        t, estado = a.pausar()
        (ex,) = executores
        assert t["id"] in ex.pausas and estado not in repr(ex.pausas) and estado not in str(ex.pausas)


def test_excecao_inesperada_ao_pausar_apaga_a_pausa_e_falha_sem_vazar(servidor, executores, monkeypatch):
    from agente_salas import servidor_a2a

    async def quebra(*a, **k):
        raise RuntimeError("detalhe interno")

    monkeypatch.setattr(servidor_a2a, "requer_escolha", quebra)
    for a in montar(servidor, Espia(servidor.url)):
        a.enviar(PEDIDO + "Doc")
        t = a.enviar(PEDIDO + "Marty")
        (ex,) = executores
        assert t["status"]["state"] == "TASK_STATE_FAILED" and mensagem(t) == "Erro interno do agente."
        assert ex.pausas == {} and "detalhe interno" not in json.dumps(t)


def textos_do_agente(t):
    return [h["parts"][0]["text"] for h in t["history"] if h["role"] == "ROLE_AGENT"]


def test_a_linha_das_alternativas_ja_esta_no_historico_durante_a_pausa(ponte):
    t, _ = ponte.pausar()
    g = ponte.get(t["id"])
    assert mensagem(g) == LINHA and textos_do_agente(g) == [LINHA]
    ponte.enviar("escolha=nao-existe", t["id"])
    ponte.enviar("escolha=tambem-nao", t["id"])
    g = ponte.get(t["id"])
    assert mensagem(g) == LINHA and set(textos_do_agente(g)) == {LINHA}
    assert len(textos_do_agente(g)) <= 3  # não cresce a cada escolha inválida além do que o SDK move
