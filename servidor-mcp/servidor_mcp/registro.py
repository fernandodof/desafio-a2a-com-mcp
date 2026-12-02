"""Registro de cada request recebido no stderr.

Fica fora do SDK, no ASGI, para registrar também os requests que o SDK recusa
antes de chegar a um handler (como os que não trazem o `_meta` obrigatório).
"""

import json
import sys

META_TRACEPARENT = "traceparent"
LIMITE_DO_CAMPO = 200
LIMITE_DO_CORPO = 4 * 1024 * 1024


def limpar(valor) -> str:
    """Texto seguro para uma linha de log: sem quebra de linha e com tamanho limitado."""
    texto = "".join(c if c.isprintable() else "?" for c in str(valor))
    return texto[:LIMITE_DO_CAMPO] + ("..." if len(texto) > LIMITE_DO_CAMPO else "")


def descrever(corpo: bytes) -> str:
    """Método, id e traceparent de um request JSON-RPC, ou o motivo de não haver."""
    try:
        mensagem = json.loads(corpo)
    except ValueError:
        return "metodo=? id=? traceparent=- (corpo que não é JSON)"
    if not isinstance(mensagem, dict):
        return "metodo=? id=? traceparent=- (corpo que não é um objeto)"
    params = mensagem.get("params")
    meta = params.get("_meta") if isinstance(params, dict) else None
    traceparent = meta.get(META_TRACEPARENT) if isinstance(meta, dict) else None
    if not isinstance(traceparent, str) or not traceparent:
        traceparent = "-"
    return (
        f"metodo={limpar(mensagem.get('method', '?'))} "
        f"id={limpar(json.dumps(mensagem.get('id')))} "
        f"traceparent={limpar(traceparent)}"
    )


class RegistroDeRequests:
    def __init__(self, app, saida=None):
        self.app = app
        self.saida = saida or sys.stderr

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        corpo = b""
        while True:
            mensagem = await receive()
            if mensagem["type"] == "http.disconnect":
                return  # o cliente saiu no meio do corpo: não há o que atender
            corpo += mensagem.get("body", b"")
            if len(corpo) > LIMITE_DO_CORPO:
                await send({"type": "http.response.start", "status": 413, "headers": []})
                await send({"type": "http.response.body", "body": b""})
                return
            if not mensagem.get("more_body"):
                break
        print(f"[mcp] {descrever(corpo)}", file=self.saida, flush=True)
        entregue = False

        async def repetir():
            nonlocal entregue
            if entregue:
                return await receive()
            entregue = True
            return {"type": "http.request", "body": corpo, "more_body": False}

        await self.app(scope, repetir, send)
