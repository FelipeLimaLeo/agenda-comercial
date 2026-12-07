import glob
import os
import sqlite3
import tempfile
import unittest

from calendario.banco import Banco
from calendario.migracoes import MIGRACOES, migrar


def criar_banco_antigo(caminho):
    """Banco como o da primeira versão: tabelas prontas e user_version 0."""
    con = sqlite3.connect(caminho)
    con.executescript("""
    CREATE TABLE clientes (id INTEGER PRIMARY KEY, nome TEXT NOT NULL UNIQUE COLLATE NOCASE,
        cor TEXT NOT NULL, token TEXT NOT NULL UNIQUE);
    CREATE TABLE colaboradores (id INTEGER PRIMARY KEY,
        nome TEXT NOT NULL UNIQUE COLLATE NOCASE, ativo INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE atividades (id INTEGER PRIMARY KEY, cliente_id INTEGER NOT NULL,
        colaborador_id INTEGER, titulo TEXT NOT NULL, descricao TEXT NOT NULL DEFAULT '',
        data TEXT, status TEXT NOT NULL DEFAULT 'pendente',
        solicitante TEXT NOT NULL DEFAULT '', contato TEXT NOT NULL DEFAULT '',
        criada_em TEXT NOT NULL DEFAULT (datetime('now')));
    INSERT INTO clientes VALUES (1, 'Prosper Capital', '#D9B427', 'tokenantigo123456789');
    INSERT INTO atividades (cliente_id, titulo, data) VALUES (1, 'Antiga', '2026-12-01');
    """)
    con.commit()
    con.close()


class Migracoes(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.caminho = os.path.join(pasta.name, "t.db")

    def copias(self):
        return glob.glob(self.caminho + ".bak-*")

    def test_banco_antigo_sem_versao_e_preservado_e_ganha_copia(self):
        criar_banco_antigo(self.caminho)
        banco = Banco(self.caminho)
        self.assertEqual(banco.atividade(1)["titulo"], "Antiga")
        self.assertEqual(banco.cliente(1)["token"], "tokenantigo123456789")
        self.assertEqual(self.copias(), [self.caminho + ".bak-v0"])

    def test_prosper_com_o_dourado_antigo_passa_para_o_da_paleta(self):
        criar_banco_antigo(self.caminho)
        self.assertEqual(Banco(self.caminho).cliente(1)["cor"], "#B3A369")

    def test_cor_escolhida_a_mao_nao_e_trocada(self):
        criar_banco_antigo(self.caminho)
        con = sqlite3.connect(self.caminho)
        con.execute("UPDATE clientes SET cor = '#112233'")
        con.commit()
        con.close()
        self.assertEqual(Banco(self.caminho).cliente(1)["cor"], "#112233")

    def test_banco_novo_nao_gera_copia(self):
        Banco(self.caminho)
        self.assertEqual(self.copias(), [])

    def test_rodar_de_novo_nao_repete_nem_copia_outra_vez(self):
        criar_banco_antigo(self.caminho)
        Banco(self.caminho)
        versao = migrar(self.caminho)
        self.assertEqual(versao, len(MIGRACOES))
        self.assertEqual(len(self.copias()), 1)

    def test_versao_gravada_e_a_ultima_migracao(self):
        Banco(self.caminho)
        con = sqlite3.connect(self.caminho)
        self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], len(MIGRACOES))
        con.close()


if __name__ == "__main__":
    unittest.main()
