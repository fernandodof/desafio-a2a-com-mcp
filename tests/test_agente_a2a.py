"""Agente A2A contra o servidor MCP real e falando JSON-RPC como o validador (sem o header A2A-Version)."""

import json
import pathlib
import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import TaskState
from conftest import subir

from agente_salas.cliente_mcp import ClienteMcp
from agente_salas.servidor_a2a import FORMATO, criar_app, ler_porta

TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"
TP = f"00-{TRACE}-00f067aa0ba902b7-01"
H = lambda hora, dia=10: f"2026-11-{dia:02d}T{hora}:00-03:00"  # noqa: E731
FALHOU = "TASK_STATE_FAILED"


class TaskStoreObservavel(InMemoryTaskStore):
    """Guarda a sequência de estados de cada Task, para provar SUBMITTED e WORKING."""

    def __init__(self):
        super().__init__()
        self.estados = {}

    async def save(self, task, *args, **kwargs):
        self.estados.setdefault(task.id, []).append(TaskState.Name(task.status.state))
        return await super().save(task, *args, **kwargs)


def _agente(url_mcp, store):
    with subir(criar_app(7300, url_mcp, store)) as porta:
        yield SimpleNamespace(base=f"http://127.0.0.1:{porta}", store=store)


@pytest.fixture
def agente(servidor):
    yield from _agente(servidor.url, TaskStoreObservavel())


def rpc(agente, metodo, params, traceparent=None):
    cabecalhos = {"traceparent": traceparent} if traceparent else {}
    r = httpx.post(f"{agente.base}/a2a", json={"jsonrpc": "2.0", "id": "1", "method": metodo, "params": params}, headers=cabecalhos, timeout=30)
    return r.json()


def enviar(agente, texto, task_id=None, traceparent=None):
    mensagem = {"messageId": f"m-{abs(hash(texto))}", "role": "ROLE_USER", "parts": [{"text": texto}]}
    if task_id:
        mensagem["taskId"] = task_id
    return rpc(agente, "SendMessage", {"message": mensagem}, traceparent)


def tarefa(resposta):
    r = resposta["result"]
    return r.get("task") or r


def pedido(sala="sala-garagem", ini="09:00", fim="10:00", quem="Marty", dia=10):
    return f"reservar sala={sala} inicio={H(ini, dia)} fim={H(fim, dia)} responsavel={quem}"


def mensagem_de(t):
    return " ".join(p.get("text", "") for p in t["status"]["message"]["parts"])


def reserva_de(t):
    (artifact,) = t["artifacts"]
    assert artifact["name"] == "reserva"
    return json.loads(artifact["parts"][0]["text"])


def test_card(agente):
    card = httpx.get(f"{agente.base}/.well-known/agent-card.json").json()
    assert card["name"] == "Central de Salas"
    assert card["provider"]["organization"] == "Hill Valley Tech"
    assert card["version"] == "1.0.0"
    (i,) = card["supportedInterfaces"]
    assert (i["protocolBinding"], i["protocolVersion"], i["url"]) == ("JSONRPC", "1.0", "http://127.0.0.1:7300/a2a")
    assert not card["capabilities"].get("streaming") and not card["capabilities"].get("pushNotifications")
    assert card["defaultInputModes"] == card["defaultOutputModes"] == ["text/plain"]
    (s,) = card["skills"]
    assert s["id"] == "reservar-sala" and s["name"] and s["description"] and s["tags"] and s["examples"]
    assert "securitySchemes" not in card


def test_reserva_livre_conclui_com_artifact_e_aparece_no_servidor(agente, servidor):
    t = tarefa(enviar(agente, pedido("sala-porao", quem="Doc Brown")))
    assert t["status"]["state"] == "TASK_STATE_COMPLETED" and t["id"] and t["contextId"]
    r = reserva_de(t)
    assert {k: r[k] for k in ("sala", "inicio", "fim", "responsavel", "politica")} == {
        "sala": "sala-porao", "inicio": H("09:00"), "fim": H("10:00"), "responsavel": "Doc Brown", "politica": "2026-11-01"}
    assert re.fullmatch(r"res-\d+", r["reserva"]) and list(r) == ["reserva", "sala", "inicio", "fim", "responsavel", "politica"]
    # a reserva existe no servidor: pedir de novo o mesmo intervalo conflita
    t2 = tarefa(enviar(agente, pedido("sala-porao", quem="Outro")))
    assert t2["status"]["state"] == FALHOU and "ocupada" in mensagem_de(t2)


def test_get_task_e_passagem_por_submitted_e_working(agente):
    t = tarefa(enviar(agente, pedido("sala-aquario")))
    g = tarefa(rpc(agente, "GetTask", {"id": t["id"]}))
    assert (g["id"], g["contextId"], g["status"]["state"]) == (t["id"], t["contextId"], "TASK_STATE_COMPLETED")
    assert reserva_de(g) == reserva_de(t)
    # o TaskStore viu a Task nascer SUBMITTED, virar WORKING e só então COMPLETED
    assert list(dict.fromkeys(agente.store.estados[t["id"]])) == ["TASK_STATE_SUBMITTED", "TASK_STATE_WORKING", "TASK_STATE_COMPLETED"]


@pytest.mark.parametrize("sala,ini,fim,esperado", [
    ("sala-inexistente", "09:00", "10:00", "Sala inexistente: sala-inexistente"),
    ("sala-garagem", "10:00", "09:00", "Intervalo invalido: fim deve ser posterior a inicio"),
    ("sala-garagem", "03:00", "04:00", "Fora da janela de uso: a politica permite reservas entre 08:00 e 20:00"),
    ("sala-garagem", "09:00", "12:00", "Duracao acima do limite: a politica permite no maximo 2 horas"),
])
def test_erro_da_tool_vira_failed_com_a_mensagem_exata(agente, sala, ini, fim, esperado):
    t = tarefa(enviar(agente, pedido(sala, ini, fim)))
    assert t["status"]["state"] == FALHOU
    assert mensagem_de(t) == esperado
    g = rpc(agente, "GetTask", {"id": t["id"]})["result"]
    assert g["status"]["message"]["parts"][0]["text"] == esperado
    # o enunciado pede a mensagem no histórico: o SDK só a move para history se chegar outro estado
    assert [h["parts"][0]["text"] for h in g["history"] if h["role"] == "ROLE_AGENT"] == [esperado]


@pytest.mark.parametrize("texto", ["oi", "reservar sala=sala-garagem", "reservar sala=a inicio=b fim=c", ""])
def test_pedido_fora_do_formato_falha_com_o_formato(agente, servidor, texto):
    t = tarefa(enviar(agente, texto or " "))
    assert t["status"]["state"] == FALHOU
    assert FORMATO in mensagem_de(t)
    assert servidor.recebidos == []  # nem chegou ao servidor MCP


def test_agente_nao_aplica_regra_de_sala(agente, servidor):
    # ids e datas estranhos passam intactos: quem recusa é o servidor MCP
    t = tarefa(enviar(agente, "reservar sala=xyz inicio=amanha fim=depois responsavel=A"))
    assert t["status"]["state"] == FALHOU and "Sala inexistente: xyz" in mensagem_de(t)
    assert [r.corpo["method"] for r in servidor.recebidos] == ["resources/read", "tools/list", "tools/call"]


def test_task_terminal_recusa_novo_send_message(agente):
    t = tarefa(enviar(agente, pedido("sala-fusca")))
    assert t["status"]["state"] == "TASK_STATE_COMPLETED"
    assert enviar(agente, "escolha=sala-mirante", task_id=t["id"])["error"]["code"] == -32004
    assert tarefa(rpc(agente, "GetTask", {"id": t["id"]}))["status"]["state"] == "TASK_STATE_COMPLETED"
    f = tarefa(enviar(agente, "oi"))
    assert enviar(agente, "reservar", task_id=f["id"])["error"]["code"] == -32004  # FAILED também é terminal


def test_task_inexistente_e_erro(agente):
    r = enviar(agente, pedido(), task_id="task-que-nao-existe")
    assert r["error"]["code"] == -32001 and "result" not in r
    assert rpc(agente, "GetTask", {"id": "task-que-nao-existe"})["error"]["code"] == -32001


def test_traceparent_vai_em_todos_os_requests_mcp(agente, servidor):
    enviar(agente, pedido("sala-mirante"), traceparent=TP)
    assert [r.corpo["method"] for r in servidor.recebidos] == ["resources/read", "tools/list", "tools/call"]
    for r in servidor.recebidos:
        filho = r.corpo["params"]["_meta"]["traceparent"]
        assert re.fullmatch(rf"00-{TRACE}-[0-9a-f]{{16}}-01", filho)
    assert servidor.log.getvalue().count(TRACE) >= 3  # e o servidor registra o trace-id


def test_sem_traceparent_nenhum_request_mcp_leva(agente, servidor):
    enviar(agente, pedido("sala-mirante", dia=11))
    assert len(servidor.recebidos) == 3
    assert all("traceparent" not in r.corpo["params"]["_meta"] for r in servidor.recebidos)


def test_servidor_mcp_fora_do_ar_falha_sem_traceback():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    porta_morta = s.getsockname()[1]
    s.close()
    for agente in _agente(f"http://127.0.0.1:{porta_morta}/mcp", TaskStoreObservavel()):
        t = tarefa(enviar(agente, pedido()))
        msg = mensagem_de(t)
        assert t["status"]["state"] == FALHOU
        assert msg == "Servidor MCP indisponível ou com resposta inválida."
        assert str(porta_morta) not in msg and "127.0.0.1" not in msg and "Errno" not in msg


def test_conflito_provisorio_falha_com_mensagem_clara(agente):
    enviar(agente, pedido("sala-garagem", "14:00", "15:00", dia=12))
    t = tarefa(enviar(agente, pedido("sala-garagem", "14:00", "15:00", "Biff", dia=12)))
    assert t["status"]["state"] == FALHOU and "ainda não é suportada" in mensagem_de(t)
    assert "requestState" not in json.dumps(t)


def test_deterministico(agente):
    a = reserva_de(tarefa(enviar(agente, pedido("sala-fusca", "09:00", "10:00", dia=13))))
    b = reserva_de(tarefa(enviar(agente, pedido("sala-fusca", "11:00", "12:00", dia=13))))
    assert list(a) == list(b) and {k: v for k, v in a.items() if k in ("sala", "politica", "responsavel")} == {
        k: v for k, v in b.items() if k in ("sala", "politica", "responsavel")}
    assert a["reserva"] != b["reserva"]


def test_tasks_concorrentes_concluem_cada_uma_com_a_sua(agente):
    horas = [("09:00", "10:00"), ("10:00", "11:00"), ("11:00", "12:00"), ("12:00", "13:00")]
    with ThreadPoolExecutor(4) as ex:
        ts = list(ex.map(lambda h: tarefa(enviar(agente, pedido("sala-mirante", *h, quem=f"P{h[0]}", dia=14))), horas))
    rs = [reserva_de(t) for t in ts]
    assert all(t["status"]["state"] == "TASK_STATE_COMPLETED" for t in ts)
    assert [r["inicio"] for r in rs] == [H(h[0], 14) for h in horas]
    assert [r["responsavel"] for r in rs] == [f"P{h[0]}" for h in horas]
    assert len({r["reserva"] for r in rs}) == 4 and len({t["id"] for t in ts}) == 4


def test_agente_nao_importa_servidor_mcp_nem_sdk_de_llm():
    codigo = "\n".join(p.read_text() for p in pathlib.Path(__file__).parents[1].glob("agente/agente_salas/*.py"))
    assert "servidor_mcp" not in codigo
    assert not re.search(r"^\s*(import|from)\s+(openai|anthropic|google\.generativeai|langchain|litellm|ollama)", codigo, re.M)


def test_porta_do_agente():
    assert ler_porta(None) == 7300 and ler_porta("") == 7300 and ler_porta("8000") == 8000
    for ruim in ("0", "65536", "abc", "-1", "70.5", "²", "٣"):
        with pytest.raises(SystemExit, match="AGENTE_PORTA inválida"):
            ler_porta(ruim)


class ClienteComPolitica(ClienteMcp):
    def ler_versao_da_politica(self, traceparent=None):
        return "v-teste"


def test_politica_do_artifact_vem_do_resource_lido_pelo_agente(servidor):
    with subir(criar_app(7300, servidor.url, cliente=ClienteComPolitica(servidor.url))) as porta:
        a = SimpleNamespace(base=f"http://127.0.0.1:{porta}")
        assert reserva_de(tarefa(enviar(a, pedido("sala-aquario", dia=15))))["politica"] == "v-teste"


class ClienteLento(ClienteMcp):
    def chamar_tool(self, *a, **k):
        time.sleep(1)
        return super().chamar_tool(*a, **k)


def test_chamada_lenta_ao_mcp_nao_trava_o_agente(servidor):
    with subir(criar_app(7300, servidor.url, cliente=ClienteLento(servidor.url))) as porta:
        a = SimpleNamespace(base=f"http://127.0.0.1:{porta}")
        envio = threading.Thread(target=enviar, args=(a, pedido("sala-aquario", dia=16)))
        envio.start()
        time.sleep(0.3)  # a Task já está esperando o MCP
        inicio = time.monotonic()
        rpc(a, "GetTask", {"id": "qualquer"})
        assert time.monotonic() - inicio < 0.3
        envio.join()


class ClienteQueQuebra(ClienteMcp):
    def chamar_tool(self, *a, **k):
        raise RuntimeError("segredo interno http://10.0.0.5:9999/mcp")


def test_excecao_inesperada_vira_task_failed_sem_vazar_o_texto(servidor):
    with subir(criar_app(7300, servidor.url, cliente=ClienteQueQuebra(servidor.url))) as porta:
        a = SimpleNamespace(base=f"http://127.0.0.1:{porta}")
        resposta = enviar(a, pedido("sala-aquario", dia=17))
        t = tarefa(resposta)
        assert t["status"]["state"] == FALHOU and mensagem_de(t) == "Erro interno do agente."
        assert "10.0.0.5" not in json.dumps(resposta)
