"""Agente como servidor A2A v1.0 (JSON-RPC em /a2a): traduz o pedido em texto para o servidor MCP.

Sem regra de negócio de sala: janela, duração, existência e conflito são do servidor MCP.
"""

import asyncio
import json
import logging
import os
import re
from dataclasses import dataclass, field

import uvicorn
from a2a.helpers.proto_helpers import new_task_from_user_message
from a2a.server.agent_execution import AgentExecutor
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes.agent_card_routes import create_agent_card_routes
from a2a.server.routes.jsonrpc_routes import create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentProvider, AgentSkill, Part, TaskState
from starlette.applications import Starlette

from .cliente_mcp import URL_PADRAO, ClienteMcp, ErroMcp, pedido_de_entrada, texto_do_resultado

log = logging.getLogger(__name__)
HOST = "127.0.0.1"
FORMATO = "reservar sala=<id> inicio=<iso8601> fim=<iso8601> responsavel=<nome>"
# inicio e fim não têm espaços; o responsavel pode ter. Só a forma é conferida aqui.
PEDIDO = re.compile(r"reservar sala=(\S+) inicio=(\S+) fim=(\S+) responsavel=(.+)", re.DOTALL)
ESCOLHA = re.compile(r"escolha=(\S+)")
RECUSAR = "recusar"


def ler_porta(texto):
    if not texto:
        return 7300
    if not (texto.isascii() and texto.isdigit()) or not 1 <= int(texto) <= 65535:
        raise SystemExit(f"AGENTE_PORTA inválida: {texto!r}; use um número de 1 a 65535")
    return int(texto)


def criar_card(porta):
    return AgentCard(
        name="Central de Salas",
        description="Reserva salas de reuniao da Hill Valley Tech.",
        provider=AgentProvider(organization="Hill Valley Tech", url="https://hillvalley.example"),
        version="1.0.0",
        supported_interfaces=[
            AgentInterface(url=f"http://{HOST}:{porta}/a2a", protocol_binding="JSONRPC", protocol_version="1.0")
        ],
        capabilities=AgentCapabilities(streaming=False, push_notifications=False, extended_agent_card=False),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=[AgentSkill(
            id="reservar-sala",
            name="Reservar sala",
            description="Reserva uma sala em um intervalo. Se houver conflito, pergunta qual alternativa usar.",
            tags=["salas", "agenda"],
            input_modes=["text/plain"],
            output_modes=["text/plain"],
            examples=["reservar sala=sala-garagem inicio=2026-11-03T14:00:00-03:00 fim=2026-11-03T15:00:00-03:00 responsavel=Marty"],
        )],
    )


async def requer_escolha(up, alternativas, primeira=False):
    """Pausa a Task com a única linha `alternativas: ...` em status.message.

    O SDK só leva status.message ao histórico na transição seguinte: na primeira pausa a mesma mensagem
    vai antes num WORKING, para o histórico já mostrar a linha (como em exemplos/wire/09). Nas escolhas
    inválidas não repete, para não duplicar o histórico a cada tentativa.
    """
    mensagem = up.new_agent_message([Part(text="alternativas: " + ", ".join(alternativas))])
    if primeira:
        await up.update_status(TaskState.TASK_STATE_WORKING, mensagem)
    await up.requires_input(mensagem)


async def falhar(up, texto):
    """FAILED com a mensagem também no histórico: o SDK só move status.message para history quando chega outro estado."""
    mensagem = up.new_agent_message([Part(text=texto)])
    await up.update_status(TaskState.TASK_STATE_WORKING, mensagem)
    await up.failed(mensagem)


@dataclass
class Pausa:
    """O que a Task pausada guarda para a continuação. `estado` é o requestState: opaco, só ecoado."""

    chave: str
    alternativas: list
    argumentos: dict
    traceparent: str | None
    estado: str = field(repr=False)


class ExecutorDeReservas(AgentExecutor):
    def __init__(self, cliente):
        self.cliente = cliente  # um por processo; o cache de tools é seguro entre threads
        # shortcut: task_id -> Pausa em memória, sem expiração própria; Task pausada que nunca recebe continuação
        # fica aqui até o restart (o MCP expira o requestState em 15 min). Trocar por disco/TTL se o agente for de longa duração.
        self.pausas = {}

    async def execute(self, context, event_queue):
        up = TaskUpdater(event_queue, context.task_id, context.context_id)
        try:
            await self._executar(context, event_queue, up)
        except Exception:
            # O detalhe fica no log do agente; o cliente A2A recebe uma Task FAILED, sem o texto do erro.
            log.exception("erro inesperado na Task %s", context.task_id)
            self.pausas.pop(context.task_id, None)
            await falhar(up, "Erro interno do agente.")

    async def _executar(self, context, event_queue, up):
        if context.current_task is not None:
            return await self._continuar(context, up)
        # O SDK exige a Task na fila (estado SUBMITTED) antes de qualquer atualização.
        await event_queue.enqueue_event(new_task_from_user_message(context.message))
        await up.start_work()
        achou = PEDIDO.fullmatch(context.get_user_input().strip())
        if not achou:
            return await falhar(up, f"Pedido fora do formato. Use: {FORMATO}")
        argumentos = dict(zip(("sala", "inicio", "fim", "responsavel"), achou.groups()))
        tp = context.call_context.state.get("headers", {}).get("traceparent")
        try:
            versao = await asyncio.to_thread(self.cliente.ler_versao_da_politica, tp)
            resultado = await asyncio.to_thread(self.cliente.chamar_tool, "reservar_sala", argumentos, traceparent=tp)
        except ErroMcp as e:
            return await self._falha_mcp(up, e, context.task_id)
        await self.interpretar(up, resultado, versao, argumentos, tp)

    async def _falha_mcp(self, up, e, task_id, continuacao=False):
        # Na continuação o requestState está em jogo e um erro pode citá-lo: o texto do servidor não vai ao
        # log nem ao cliente, só o código. Antes da pausa não há estado e o detalhe fica no log.
        log.warning("falha ao falar com o servidor MCP na Task %s: %s", task_id, f"código {e.code}" if continuacao else e)
        if e.code is None:  # transporte ou resposta malformada: a URL interna e o erro do sistema não saem do agente
            return await falhar(up, "Servidor MCP indisponível ou com resposta inválida.")
        await falhar(up, f"Falha ao falar com o servidor MCP (código {e.code}).")

    async def _continuar(self, context, up):
        task_id = context.task_id
        pausa = self.pausas.get(task_id)
        if pausa is None:
            # Sem pausa guardada (restart com Task persistida, ou outra continuação já a levou): o MCP nem é chamado.
            # O SDK serializa as mensagens de uma Task; se a outra continuação já a concluiu, este FAILED é descartado.
            return await falhar(up, "Esta Task não está aguardando uma escolha: a pausa não está mais no agente. Envie um novo pedido.")
        achou = ESCOLHA.fullmatch(context.get_user_input().strip())
        escolha = achou[1] if achou else None
        if escolha != RECUSAR and escolha not in pausa.alternativas:
            # Escolha fora do que o servidor ofereceu: a pausa fica como está e nada vai ao MCP.
            return await requer_escolha(up, pausa.alternativas)
        del self.pausas[task_id]  # sem await desde o get: duas continuações da mesma Task não passam as duas
        await up.start_work()
        resposta = {"action": "decline"} if escolha == RECUSAR else {"action": "accept", "content": {"sala": escolha}}
        tp = pausa.traceparent  # o trace da Task é o da mensagem que a abriu; o header da continuação é ignorado
        try:
            versao = await asyncio.to_thread(self.cliente.ler_versao_da_politica, tp)
            resultado = await asyncio.to_thread(
                self.cliente.chamar_tool, "reservar_sala", pausa.argumentos,
                traceparent=tp, input_responses={pausa.chave: resposta}, request_state=pausa.estado)
        except ErroMcp as e:
            return await self._falha_mcp(up, e, task_id, continuacao=True)
        if escolha == RECUSAR and not resultado.get("isError") and (resultado.get("structuredContent") or {}).get("reservado") is False:
            return await up.cancel(up.new_agent_message([Part(text="Reserva recusada: nenhuma sala foi reservada.")]))
        await self.interpretar(up, resultado, versao, pausa.argumentos, tp, continuacao=True)

    async def interpretar(self, up, resultado, versao, argumentos, tp, continuacao=False):
        """Único ponto onde o resultado do MCP vira estado da Task."""
        if resultado.get("isError"):
            return await falhar(up, texto_do_resultado(resultado))
        if resultado.get("resultType") == "input_required":
            if continuacao:
                return await falhar(up, "O servidor MCP pediu outra escolha, que o agente não sabe responder.")
            try:
                chave, alternativas, requisicao = pedido_de_entrada(resultado)
            except ErroMcp as e:
                return await self._falha_mcp(up, e, up.task_id, continuacao=continuacao)
            self.pausas[up.task_id] = Pausa(chave, alternativas, argumentos, tp, requisicao)
            return await requer_escolha(up, alternativas, primeira=True)
        try:
            r = resultado["structuredContent"]
            reserva = {c: r[c] for c in ("reserva", "sala", "inicio", "fim", "responsavel")} | {"politica": versao}
        except (KeyError, TypeError):
            return await falhar(up, "Resposta do servidor MCP fora do formato esperado.")
        await up.add_artifact([Part(text=json.dumps(reserva, ensure_ascii=False))], name="reserva")
        await up.complete()

    async def cancel(self, context, event_queue):
        self.pausas.pop(context.task_id, None)
        await TaskUpdater(event_queue, context.task_id, context.context_id).cancel()


class VersaoPadrao:
    """O validador não envia A2A-Version e o SDK trata a ausência como 0.3 (-32009): acrescenta 1.0."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and not any(k == b"a2a-version" for k, _ in scope["headers"]):
            scope["headers"] = [*scope["headers"], (b"a2a-version", b"1.0")]
        await self.app(scope, receive, send)


def criar_app(porta=7300, url_mcp=URL_PADRAO, task_store=None, cliente=None):
    card = criar_card(porta)
    handler = DefaultRequestHandler(
        agent_executor=ExecutorDeReservas(cliente or ClienteMcp(url_mcp)), task_store=task_store or InMemoryTaskStore(), agent_card=card
    )
    return VersaoPadrao(Starlette(routes=[*create_agent_card_routes(card), *create_jsonrpc_routes(handler, "/a2a")]))


def main():
    porta = ler_porta(os.getenv("AGENTE_PORTA"))
    uvicorn.run(criar_app(porta, os.getenv("MCP_URL", URL_PADRAO)), host=HOST, port=porta, log_level="warning")
