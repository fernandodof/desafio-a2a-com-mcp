"""Servidor MCP da Central de Salas: tools, resource e transporte."""

import json

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel

from . import config
from .dominio import Agenda, ErroDeRegra, versao_da_politica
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


def criar_servidor() -> MCPServer:
    salas = carregar_salas()
    politica = (config.DIR_DADOS / "politica-de-uso.md").read_text(encoding="utf-8")
    agenda = Agenda([s.model_dump() for s in salas], carregar_reservas())
    servidor = MCPServer("central-de-salas", version="1.0.0")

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

    @servidor.tool()
    def reservar_sala(sala: str, inicio: str, fim: str, responsavel: str) -> CallToolResult:
        """Reserva uma sala em um intervalo.

        Args:
            sala: id da sala, como sala-garagem.
            inicio: início da reserva, em ISO 8601 com fuso.
            fim: fim da reserva, em ISO 8601 com fuso.
            responsavel: nome de quem reserva.
        """
        try:
            r = agenda.reservar(sala, inicio, fim, responsavel)
        except ErroDeRegra as e:
            return erro(str(e))
        return resultado({
            "reserva": r["id"], "reservado": True, "sala": sala, "inicio": inicio, "fim": fim,
            "responsavel": responsavel, "politica": versao_da_politica(politica), "motivo": None,
        })

    @servidor.resource("politica://uso", mime_type="text/markdown")
    def politica_de_uso() -> str:
        """Política de uso das salas, com a versão na primeira linha."""
        return politica

    return servidor


def criar_app():
    """Aplicação ASGI: o servidor MCP atrás do registro de requests no stderr."""
    return RegistroDeRequests(criar_servidor().streamable_http_app())
