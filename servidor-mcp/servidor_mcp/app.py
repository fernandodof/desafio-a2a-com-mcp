"""Servidor MCP da Central de Salas: tools, resource e transporte."""

import json
import os

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.request_state import RequestStateSecurity
from mcp.shared.exceptions import MCPError
from mcp.types import CallToolResult, TextContent
from mcp_types import (
    INVALID_PARAMS,
    MISSING_REQUIRED_CLIENT_CAPABILITY,
    ElicitRequest,
    ElicitRequestFormParams,
    InputRequiredResult,
)
from pydantic import BaseModel

from . import config
from .dominio import Agenda, ConflitoDeHorario, ErroDeRegra, versao_da_politica
from .registro import RegistroDeRequests


class Sala(BaseModel):
    id: str
    nome: str
    capacidade: int
    recursos: list[str]


class Salas(BaseModel):
    salas: list[Sala]


def carregar_salas() -> list[Sala]:
    dados = json.loads((config.DIR_DADOS / "salas.json").read_text(encoding="utf-8"))
    return [Sala(**sala) for sala in dados]


def carregar_reservas() -> list[dict]:
    return json.loads((config.DIR_DADOS / "reservas.json").read_text(encoding="utf-8"))


def resultado(dados: dict) -> CallToolResult:
    texto = json.dumps(dados, indent=2, ensure_ascii=False)
    return CallToolResult(content=[TextContent(text=texto)], structured_content=dados)


def erro(mensagem: str) -> CallToolResult:
    # Devolvido, não levantado: o SDK trocaria a mensagem por "Error executing tool ...".
    return CallToolResult(content=[TextContent(text=mensagem)], is_error=True)


CHAVE_ESCOLHA = "escolha_de_sala"
# Entre 5 e 30 minutos (enunciado): tempo de um humano escolher, sem deixar o estado vivo por muito tempo.
TTL_DO_ESTADO = 900
CAMPOS_DO_ESTADO = ("sala", "inicio", "fim", "responsavel")


def estado_selado(texto: str) -> dict:
    """O selo do SDK garante que o estado é nosso, não que tem este formato: valida o JSON."""
    try:
        estado = json.loads(texto)
        ok = isinstance(estado, dict) and all(isinstance(estado.get(c), str) for c in CAMPOS_DO_ESTADO)
        ok = ok and isinstance(estado.get("alternativas"), list) and all(isinstance(a, str) for a in estado["alternativas"])
    except ValueError:
        ok = False
    if not ok:
        raise MCPError(code=INVALID_PARAMS, message="Invalid or expired requestState")
    return estado


def criar_servidor(segredo: str | None) -> MCPServer:
    salas = carregar_salas()
    politica = (config.DIR_DADOS / "politica-de-uso.md").read_text(encoding="utf-8")
    agenda = Agenda([s.model_dump() for s in salas], carregar_reservas())
    # A chave vem do ambiente e é a mesma entre restarts: o requestState selado antes vale depois.
    seguranca = RequestStateSecurity(keys=[config.ler_segredo(segredo)], ttl=TTL_DO_ESTADO)
    servidor = MCPServer("central-de-salas", version="1.0.0", request_state_security=seguranca)

    @servidor.tool()
    def listar_salas() -> Salas:
        """Lista todas as salas com capacidade e recursos."""
        return Salas(salas=salas)

    @servidor.tool()
    def consultar_disponibilidade(sala: str, inicio: str, fim: str) -> CallToolResult:
        """Informa se uma sala está livre em um intervalo.

        Args:
            sala: id da sala, como sala-garagem.
            inicio: início do intervalo, em ISO 8601 com fuso.
            fim: fim do intervalo, em ISO 8601 com fuso.
        """
        try:
            return resultado(agenda.consultar(sala, inicio, fim))
        except ErroDeRegra as e:
            return erro(str(e))

    def reservado(r: dict, sala: str, inicio: str, fim: str, responsavel: str) -> CallToolResult:
        return resultado({
            "reserva": r["id"], "reservado": True, "sala": sala, "inicio": inicio, "fim": fim,
            "responsavel": responsavel, "politica": versao_da_politica(politica), "motivo": None,
        })

    def retomar(ctx: Context) -> CallToolResult:
        """Retry: tudo vem do requestState selado; os arguments do retry são ignorados."""
        estado = estado_selado(ctx.request_state)
        resposta = (ctx.input_responses or {}).get(CHAVE_ESCOLHA)
        acao = getattr(resposta, "action", None)
        if acao not in ("accept", "decline", "cancel"):
            raise MCPError(code=INVALID_PARAMS, message=f"inputResponses precisa trazer a chave {CHAVE_ESCOLHA!r} com uma resposta de elicitation")
        if acao != "accept":
            motivo = "recusado" if acao == "decline" else "cancelado"
            return resultado({
                "reserva": None, "reservado": False, "sala": None, "inicio": None, "fim": None,
                "responsavel": None, "politica": None, "motivo": motivo,
            })
        escolha = (resposta.content or {}).get("sala")
        if escolha not in estado["alternativas"]:
            return erro(f"Escolha invalida: escolha uma destas salas: {', '.join(estado['alternativas'])}")
        try:
            r = agenda.reservar(escolha, estado["inicio"], estado["fim"], estado["responsavel"])
        except ErroDeRegra as e:  # a sala escolhida foi ocupada durante a pausa
            return erro(str(e))
        return reservado(r, escolha, estado["inicio"], estado["fim"], estado["responsavel"])

    @servidor.tool()
    def reservar_sala(sala: str, inicio: str, fim: str, responsavel: str, ctx: Context) -> CallToolResult | InputRequiredResult:
        """Reserva uma sala em um intervalo. Em conflito, oferece salas alternativas (input_required).

        Args:
            sala: id da sala, como sala-garagem.
            inicio: início da reserva, em ISO 8601 com fuso.
            fim: fim da reserva, em ISO 8601 com fuso.
            responsavel: nome de quem reserva.
        """
        if ctx.request_state is not None:
            return retomar(ctx)
        try:
            r = agenda.reservar(sala, inicio, fim, responsavel)
        except ConflitoDeHorario as e:
            alternativas = [s["id"] for s in agenda.alternativas(sala, inicio, fim)]
            if not alternativas:
                return erro("Sem alternativas disponiveis no intervalo")
            elicitation = ctx.client_capabilities and ctx.client_capabilities.elicitation
            if not (elicitation and elicitation.form is not None):
                raise MCPError(
                    code=MISSING_REQUIRED_CLIENT_CAPABILITY,
                    message="O cliente precisa declarar elicitation em form mode para escolher uma sala alternativa",
                    data={"requiredCapabilities": {"elicitation": {"form": {}}}},
                ) from e
            pedido = ElicitRequest(params=ElicitRequestFormParams(
                message=f"A sala {sala} esta ocupada nesse intervalo. Escolha uma alternativa.",
                requested_schema={
                    "type": "object",
                    "properties": {"sala": {"type": "string", "enum": alternativas, "title": "Sala"}},
                    "required": ["sala"],
                },
            ))
            estado = {"sala": sala, "inicio": inicio, "fim": fim, "responsavel": responsavel, "alternativas": alternativas}
            return InputRequiredResult(input_requests={CHAVE_ESCOLHA: pedido}, request_state=json.dumps(estado))
        except ErroDeRegra as e:
            return erro(str(e))
        return reservado(r, sala, inicio, fim, responsavel)

    @servidor.resource("politica://uso", mime_type="text/markdown")
    def politica_de_uso() -> str:
        """Política de uso das salas, com a versão na primeira linha."""
        return politica

    return servidor


def criar_app(segredo: str | None = None):
    """Aplicação ASGI: o servidor MCP atrás do registro de requests no stderr.

    Sem `segredo`, lê REQUEST_STATE_SECRET do ambiente (ausente ou curto: não sobe).
    """
    segredo = os.getenv("REQUEST_STATE_SECRET") if segredo is None else segredo
    return RegistroDeRequests(criar_servidor(segredo).streamable_http_app())
