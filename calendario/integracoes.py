"""Lê as chaves dos aplicativos Google e Microsoft do arquivo integracoes.json."""
import json


def carregar_integracoes(pasta):
    caminho = pasta / "integracoes.json"
    if not caminho.exists():
        return {}
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except json.JSONDecodeError as erro:
        # Só a posição do erro: o conteúdo do arquivo tem segredos e não vai para a mensagem.
        raise ValueError(
            f"integracoes.json está com formato inválido (linha {erro.lineno}, "
            f"coluna {erro.colno}).") from None
    if not isinstance(dados, dict):
        raise ValueError("integracoes.json deve conter um objeto com 'google' e/ou 'microsoft'.")
    return dados
