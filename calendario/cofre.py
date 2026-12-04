"""Cifra as autorizações das agendas; a chave fica fora do banco."""
from cryptography.fernet import Fernet, InvalidToken

from .segredos import guardado


class Cofre:
    def __init__(self, chave):
        self._fernet = Fernet(chave)

    def cifrar(self, texto):
        return self._fernet.encrypt(texto.encode()).decode()

    def decifrar(self, token):
        try:
            return self._fernet.decrypt(token.encode()).decode()
        except InvalidToken:
            raise ValueError("Não foi possível decifrar: a chave do cofre mudou?") from None


def carregar_cofre(pasta):
    chave = guardado(pasta / "chave_cofre.txt", lambda: Fernet.generate_key().decode())
    return Cofre(chave.encode())
