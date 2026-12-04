"""Arquivos de segredo: criados uma vez, legíveis só pelo dono."""
import os


def guardado(caminho, gerar):
    """Lê o segredo do arquivo; na primeira vez, gera com permissão 0600."""
    try:
        descritor = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return caminho.read_text().strip()
    valor = gerar()
    with os.fdopen(descritor, "w") as arquivo:
        arquivo.write(valor + "\n")
    return valor
