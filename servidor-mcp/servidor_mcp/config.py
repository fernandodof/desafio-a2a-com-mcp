"""Caminhos e portas do servidor."""

import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
DIR_DADOS = RAIZ / "dados"

HOST = "127.0.0.1"
PORTA = int(os.getenv("MCP_PORTA") or 7301)
