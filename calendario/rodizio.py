"""Rodízio: escolhe, na ordem da fila, o primeiro vendedor livre no horário."""
import dataclasses
import logging
import threading

from .regras import dentro_do_expediente, intervalo


class ConsultaFalhou(Exception):
    """A agenda externa não respondeu; a pessoa não pode ser presumida livre."""


@dataclasses.dataclass(frozen=True)
class Resultado:
    colaborador_id: int | None
    motivo: str = ""
    falhas: tuple = ()


# Uma distribuição por vez: a segunda enxerga a atribuição da primeira.
_TRAVA = threading.Lock()


def _impedimento(banco, atividade, relogio):
    """Motivo pelo qual a atividade não entra no rodízio, ou None."""
    janela = intervalo(atividade["data"], atividade["hora"], atividade["duracao_min"])
    if janela is None:
        return "Sem data e horário definidos"
    inicio, fim = janela
    if inicio <= relogio():
        return "Horário que já passou"
    if not dentro_do_expediente(inicio, fim, banco.config()):
        return "Fora do expediente"
    return None


def distribuir(banco, atividade_id, ocupado_na_agenda, relogio, exigir_agenda=False):
    """Atribui a atividade ao primeiro livre da fila, ou a deixa em espera com o motivo.

    `ocupado_na_agenda(usuario, inicio, fim) -> bool` consulta a agenda externa e pode
    levantar ConsultaFalhou. Quem foi pulado por estar ocupado mantém a posição;
    quem recebe vai para o fim da fila.
    """
    with _TRAVA:
        atividade = banco.atividade(atividade_id)
        if atividade is None:
            return Resultado(None, "Atividade não encontrada.")
        if atividade["colaborador_id"] is not None or atividade["status"] == "concluida":
            return Resultado(atividade["colaborador_id"])
        motivo = _impedimento(banco, atividade, relogio)
        if motivo:
            banco.atribuir(atividade_id, None, motivo)
            return Resultado(None, motivo)
        inicio, fim = intervalo(atividade["data"], atividade["hora"], atividade["duracao_min"])
        falhas = []
        for pessoa in banco.fila(exigir_agenda):
            if banco.ocupado_no_sistema(pessoa["id"], inicio, fim, atividade_id):
                continue
            try:
                if ocupado_na_agenda(pessoa, inicio, fim):
                    continue
            except Exception as erro:  # noqa: BLE001 - qualquer falha pula a pessoa (7.3.6)
                logging.getLogger("calendario").warning(
                    "consulta de agenda falhou (%s)", type(erro).__name__)
                falhas.append(pessoa)
                continue
            banco.atribuir(atividade_id, pessoa["id"], passar_vez=True)
            return Resultado(pessoa["id"], "", tuple(f["id"] for f in falhas))
        motivo = "Ninguém disponível no horário"
        if falhas:
            nomes = ", ".join(f["nome"] for f in falhas)
            motivo += f" (não foi possível consultar a agenda de {nomes})"
        banco.atribuir(atividade_id, None, motivo)
        return Resultado(None, motivo, tuple(f["id"] for f in falhas))
