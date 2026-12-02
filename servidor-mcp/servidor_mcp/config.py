"""Caminhos e portas do servidor."""

import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
# Fora do modo editável a RAIZ não é o repositório: DIR_DADOS aponta para dados/.
DIR_DADOS = Path(os.getenv("DIR_DADOS") or RAIZ / "dados")

HOST = "127.0.0.1"


def ler_porta(texto: str | None) -> int:
    if not texto:
        return 7301
    if not texto.isdigit() or not 1 <= int(texto) <= 65535:
        raise SystemExit(f"MCP_PORTA inválida: {texto!r}; use um número de 1 a 65535")
    return int(texto)


PORTA = ler_porta(os.getenv("MCP_PORTA"))
