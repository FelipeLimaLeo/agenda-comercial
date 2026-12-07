"""Contrato comum aos provedores de agenda (Google, Microsoft) e ao provedor falso dos testes."""
import dataclasses
import datetime
from typing import Protocol

from .rodizio import ConsultaFalhou  # noqa: F401 - reexportado para os provedores


class EventoNaoEncontrado(Exception):
    """O evento já não existe na agenda (apagado à mão ou em outra agenda)."""


class ReautorizacaoNecessaria(Exception):
    """A pessoa revogou ou perdeu o acesso: precisa conectar a agenda de novo."""


@dataclasses.dataclass
class Conexao:
    provedor: str
    email: str
    refresh_token: str
    extras: dict
    renovada: bool = False  # o provedor trocou o refresh_token: quem chamou deve guardá-lo


@dataclasses.dataclass
class Evento:
    titulo: str
    descricao: str
    inicio: datetime.datetime  # horário local de Brasília, sem fuso
    fim: datetime.datetime
    lembrete_min: int = 30


class Provedor(Protocol):
    nome: str

    def url_autorizacao(self, estado: str) -> str: ...

    def trocar_codigo(self, codigo: str) -> Conexao: ...

    def ocupado(self, conexao: Conexao, inicio: datetime.datetime,
                fim: datetime.datetime) -> bool: ...

    def ocupacoes(self, conexao: Conexao, inicio: datetime.datetime,
                  fim: datetime.datetime) -> list: ...

    def criar_evento(self, conexao: Conexao, evento: Evento) -> str: ...

    def atualizar_evento(self, conexao: Conexao, evento_id: str, evento: Evento) -> None: ...

    def apagar_evento(self, conexao: Conexao, evento_id: str) -> None: ...
