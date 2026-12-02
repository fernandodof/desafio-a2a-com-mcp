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


def ler_segredo(texto: str | None) -> str:
    """REQUEST_STATE_SECRET: usado como está (o SDK deriva a chave com HKDF), sem decodificar hex.

    Exige 32 bytes ou mais em UTF-8: `secrets.token_hex(32)` dá 64 caracteres.
    shortcut: só o tamanho é conferido, nao a aleatoriedade; quem escolhe "aaaa..." passa. Melhorar se o segredo deixar de ser gerado pelo operador.
    A mensagem nunca traz o valor.
    """
    texto = (texto or "").strip()
    if not texto:
        raise SystemExit("REQUEST_STATE_SECRET ausente: defina com `export REQUEST_STATE_SECRET=$(python3 -c \"import secrets; print(secrets.token_hex(32))\")`")
    if len(texto.encode()) < 32:
        raise SystemExit("REQUEST_STATE_SECRET curto demais: use pelo menos 32 bytes, por exemplo `python3 -c \"import secrets; print(secrets.token_hex(32))\"`")
    return texto
