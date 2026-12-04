"""Peças comuns aos provedores: configuração, e-mail do id_token e cache do token de acesso."""
import base64
import json
import time


def exigir_config(config, campos, nome):
    faltando = [c for c in campos if not config.get(c)]
    if faltando:  # só os nomes dos campos, nunca os valores
        raise ValueError(f"Configuração de {nome} incompleta: faltam {', '.join(faltando)}.")


def email_do_id_token(id_token):
    """E-mail da conta, lido do id_token recebido direto do provedor por HTTPS."""
    try:
        corpo = id_token.split(".")[1]
        dados = json.loads(base64.urlsafe_b64decode(corpo + "=" * (-len(corpo) % 4)))
    except (IndexError, ValueError, AttributeError):
        return ""
    return dados.get("email") or dados.get("preferred_username") or ""


class CacheDeAcesso:
    """Guarda o token de acesso (só em memória) até um minuto antes de expirar."""

    def __init__(self, agora=time.time):
        self.agora, self._itens = agora, {}

    def obter(self, chave):
        item = self._itens.get(chave)
        return item[0] if item and item[1] > self.agora() + 60 else None

    def guardar(self, chave, acesso, expira_em_segundos):
        self._itens[chave] = (acesso, self.agora() + int(expira_em_segundos))

    def esquecer(self, chave):
        self._itens.pop(chave, None)
