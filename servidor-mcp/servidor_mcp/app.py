"""Servidor MCP da Central de Salas: tools, resource e transporte."""

import json

from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel

from . import config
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


def criar_servidor() -> MCPServer:
    salas = carregar_salas()
    politica = (config.DIR_DADOS / "politica-de-uso.md").read_text(encoding="utf-8")
    servidor = MCPServer("central-de-salas", version="1.0.0")

    @servidor.tool()
    def listar_salas() -> Salas:
        """Lista todas as salas com capacidade e recursos."""
        return Salas(salas=salas)

    @servidor.tool()
    def consultar_disponibilidade(sala: str, inicio: str, fim: str) -> dict:
        """Informa se uma sala está livre em um intervalo.

        Args:
            sala: id da sala, como sala-garagem.
            inicio: início do intervalo, em ISO 8601 com fuso.
            fim: fim do intervalo, em ISO 8601 com fuso.
        """
        raise NotImplementedError("entra na T3")

    @servidor.tool()
    def reservar_sala(sala: str, inicio: str, fim: str, responsavel: str) -> dict:
        """Reserva uma sala em um intervalo.

        Args:
            sala: id da sala, como sala-garagem.
            inicio: início da reserva, em ISO 8601 com fuso.
            fim: fim da reserva, em ISO 8601 com fuso.
            responsavel: nome de quem reserva.
        """
        raise NotImplementedError("entra na T3")

    @servidor.resource("politica://uso", mime_type="text/markdown")
    def politica_de_uso() -> str:
        """Política de uso das salas, com a versão na primeira linha."""
        return politica

    return servidor


def criar_app():
    """Aplicação ASGI: o servidor MCP atrás do registro de requests no stderr."""
    return RegistroDeRequests(criar_servidor().streamable_http_app())
