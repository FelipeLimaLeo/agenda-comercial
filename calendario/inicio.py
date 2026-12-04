"""Monta a aplicação a partir das variáveis de ambiente."""
import os
import pathlib
import secrets

from .banco import Banco
from .cofre import carregar_cofre
from .integracoes import carregar_integracoes
from .provedores import criar_provedores
from .segredos import guardado
from .web import criar_app

PASTA_PADRAO = pathlib.Path(__file__).resolve().parent.parent / "dados"


def pasta_dados(ambiente=os.environ):
    pasta = pathlib.Path(ambiente.get("CALENDARIO_DADOS") or PASTA_PADRAO)
    pasta.mkdir(mode=0o700, parents=True, exist_ok=True)
    return pasta


def abrir_banco(ambiente=os.environ):
    return Banco(str(pasta_dados(ambiente) / "calendario.db"))


def montar(ambiente=os.environ):
    pasta = pasta_dados(ambiente)
    segredo = guardado(pasta / "segredo.txt", lambda: secrets.token_hex(32))
    cofre = carregar_cofre(pasta)
    provedores = criar_provedores(carregar_integracoes(pasta))
    return criar_app(abrir_banco(ambiente), segredo.encode(), provedores=provedores,
                     cofre=cofre, confiar_proxy=ambiente.get("CALENDARIO_PROXY") == "1")
