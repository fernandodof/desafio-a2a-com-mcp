"""CLI do cliente MCP: `agente-cli reservar sala=... inicio=... fim=... responsavel=...`."""

import argparse
import json
import os
import sys

from .cliente_mcp import URL_PADRAO, ClienteMcp, ErroMcp, pedido_de_entrada, texto_do_resultado

CAMPOS = ("sala", "inicio", "fim", "responsavel")


def main(argv=None):
    p = argparse.ArgumentParser(prog="agente-cli")
    p.add_argument("comando", choices=["reservar"])
    p.add_argument("campos", nargs="+", metavar="campo=valor", help="sala, inicio, fim e responsavel")
    p.add_argument("--escolha", help="id da sala alternativa ou 'recusar' (sem a flag, pergunta no terminal)")
    p.add_argument("--traceparent", help="traceparent recebido; o trace-id vai em todos os requests")
    args = p.parse_args(argv)
    argumentos = dict(c.partition("=")[::2] for c in args.campos)
    if sorted(argumentos) != sorted(CAMPOS):
        p.error(f"informe exatamente {', '.join(CAMPOS)} no formato campo=valor")

    cliente = ClienteMcp(os.getenv("MCP_URL", URL_PADRAO))
    tp = args.traceparent
    try:
        print(f"política de uso: versão {cliente.ler_versao_da_politica(tp)}", file=sys.stderr)
        resultado = cliente.chamar_tool("reservar_sala", argumentos, traceparent=tp)
        if resultado.get("resultType") == "input_required":
            chave, alternativas, estado = pedido_de_entrada(resultado)
            escolha = args.escolha
            if escolha is None:
                print(f"Sala ocupada. Alternativas: {', '.join(alternativas)}", file=sys.stderr)
                escolha = input("Escolha uma sala (ou 'recusar'): ").strip()
            resposta = {"action": "decline"} if escolha == "recusar" else {"action": "accept", "content": {"sala": escolha}}
            resultado = cliente.chamar_tool(
                "reservar_sala", argumentos, traceparent=tp, input_responses={chave: resposta}, request_state=estado
            )
            if resultado.get("resultType") == "input_required":
                raise ErroMcp(None, "O servidor pediu uma nova escolha depois da resposta")
    except ErroMcp as e:
        print(f"Erro: {e}", file=sys.stderr)
        return 1
    except EOFError:
        print("Erro: nenhuma escolha informada (use --escolha)", file=sys.stderr)
        return 1
    if resultado.get("isError"):
        print(f"Erro: {texto_do_resultado(resultado)}", file=sys.stderr)
        return 1
    print(json.dumps(resultado.get("structuredContent", resultado), ensure_ascii=False, indent=2))
    return 0
