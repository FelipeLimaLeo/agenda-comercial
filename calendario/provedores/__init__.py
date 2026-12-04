"""Provedores de agenda configurados em integracoes.json."""
from ..transporte import pedir


def criar_provedores(config, transporte=pedir):
    """Devolve {nome: provedor} só para o que estiver configurado."""
    provedores = {}
    if config.get("google"):
        from .google import Google
        provedores["google"] = Google(config["google"], transporte)
    if config.get("microsoft"):
        from .microsoft import Microsoft
        provedores["microsoft"] = Microsoft(config["microsoft"], transporte)
    return provedores
