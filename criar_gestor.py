#!/usr/bin/env python3
"""Cria o primeiro gestor (ou outro) direto no servidor. Uso: python3 criar_gestor.py"""
import getpass
import sys

from calendario.inicio import abrir_banco
from calendario.regras import ErroValidacao


def principal(banco, perguntar=input, perguntar_senha=getpass.getpass):
    nome = perguntar("Nome: ").strip()
    email = perguntar("E-mail: ").strip()
    senha = perguntar_senha("Senha (8 caracteres ou mais): ")
    if senha != perguntar_senha("Repita a senha: "):
        raise ErroValidacao("As senhas não conferem.")
    return banco.criar_usuario(nome, email, "gestor", senha)


if __name__ == "__main__":
    try:
        principal(abrir_banco())
    except (ErroValidacao, KeyboardInterrupt, EOFError) as erro:
        sys.exit(f"Não foi possível criar o gestor: {erro}" if str(erro) else 1)
    print("Gestor criado. Entre pelo navegador com esse e-mail e senha.")
