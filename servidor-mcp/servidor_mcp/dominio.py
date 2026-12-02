"""Regras de negócio das salas, sem SDK: política, conflitos, códigos e alternativas."""

import re
import threading
from datetime import datetime, time, timedelta, timezone

FUSO = timezone(timedelta(hours=-3))
ABERTURA, FECHAMENTO = time(8, 0), time(20, 0)
DURACAO_MAXIMA = timedelta(hours=2)


class ErroDeRegra(Exception):
    """Erro de execução previsto; a mensagem vai ao cliente como está."""


def versao_da_politica(texto: str) -> str:
    achado = re.match(r"\s*versao:\s*(\S+)", texto)
    return achado.group(1) if achado else "desconhecida"


def ler_data(valor: str) -> datetime:
    try:
        data = datetime.fromisoformat(valor)
        if data.utcoffset() is not None:
            return data.astimezone(FUSO)  # OverflowError em anos extremos como 0001 e 9999
    except (ValueError, TypeError, OverflowError):
        pass
    raise ErroDeRegra(f"Data invalida: use ISO 8601 com fuso, como 2026-11-03T09:00:00-03:00 (recebido: {str(valor)[:60]})")


def validar(salas: dict, sala: str, inicio: str, fim: str) -> tuple[datetime, datetime]:
    """Ordem: sala, formato das datas, fim > inicio, janela, duração."""
    if sala not in salas:
        raise ErroDeRegra(f"Sala inexistente: {sala}")
    ini, fi = ler_data(inicio), ler_data(fim)
    if fi <= ini:
        raise ErroDeRegra("Intervalo invalido: fim deve ser posterior a inicio")
    if ini < datetime.combine(ini.date(), ABERTURA, FUSO) or fi > datetime.combine(ini.date(), FECHAMENTO, FUSO):
        raise ErroDeRegra("Fora da janela de uso: a politica permite reservas entre 08:00 e 20:00")
    if fi - ini > DURACAO_MAXIMA:
        raise ErroDeRegra("Duracao acima do limite: a politica permite no maximo 2 horas")
    return ini, fi


def sobrepoe(reserva: dict, ini: datetime, fi: datetime) -> bool:
    # Adjacente (fim == início do outro) não conflita.
    return datetime.fromisoformat(reserva["inicio"]) < fi and ini < datetime.fromisoformat(reserva["fim"])


class Agenda:
    def __init__(self, salas: list[dict], reservas: list[dict]):
        self.salas = {s["id"]: s for s in salas}
        self.reservas = list(reservas)
        self.trava = threading.Lock()

    def conflitos(self, sala: str, ini: datetime, fi: datetime) -> list[dict]:
        return [r for r in self.reservas if r["sala"] == sala and sobrepoe(r, ini, fi)]

    def consultar(self, sala: str, inicio: str, fim: str) -> dict:
        ini, fi = validar(self.salas, sala, inicio, fim)
        conflitos = self.conflitos(sala, ini, fi)
        return {"sala": sala, "inicio": inicio, "fim": fim, "livre": not conflitos, "conflitos": conflitos}

    def reservar(self, sala: str, inicio: str, fim: str, responsavel: str) -> dict:
        """Cria a reserva. Levanta ErroDeRegra se a política ou um conflito impedir."""
        if not responsavel.strip() or len(responsavel) > 100:
            raise ErroDeRegra("Responsavel invalido: informe o nome de quem reserva, com ate 100 caracteres")
        with self.trava:
            ini, fi = validar(self.salas, sala, inicio, fim)
            if self.conflitos(sala, ini, fi):
                # shortcut: conflito vira erro simples, a T4 troca por input_required com alternativas.
                raise ErroDeRegra(f"Conflito de horario: a sala {sala} ja esta reservada nesse intervalo")
            numero = max((int(r["id"][4:]) for r in self.reservas), default=0) + 1
            reserva = {"id": f"res-{numero:04d}", "sala": sala, "inicio": inicio, "fim": fim, "responsavel": responsavel}
            self.reservas.append(reserva)
            return reserva

    def alternativas(self, sala: str, inicio: str, fim: str) -> list[dict]:
        """Até 3 salas livres no intervalo, de capacidade igual ou maior, da menor para a maior."""
        ini, fi = validar(self.salas, sala, inicio, fim)
        capacidade = self.salas[sala]["capacidade"]
        livres = [
            s for s in self.salas.values()
            if s["id"] != sala and s["capacidade"] >= capacidade and not self.conflitos(s["id"], ini, fi)
        ]
        return sorted(livres, key=lambda s: (s["capacidade"], s["id"]))[:3]
