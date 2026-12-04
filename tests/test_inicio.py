import os
import stat
import tempfile
import unittest

from calendario.inicio import abrir_banco, montar
from tests.test_web import Navegador


class Inicio(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.dados = os.path.join(pasta.name, "dados")
        self.ambiente = {"CALENDARIO_DADOS": self.dados}

    def arquivo(self, nome):
        return os.path.join(self.dados, nome)

    def test_cria_o_segredo_privado_e_nao_cria_senha_unica(self):
        montar(self.ambiente)
        modo = stat.S_IMODE(os.stat(self.arquivo("segredo.txt")).st_mode)
        self.assertEqual(modo, 0o600)
        self.assertFalse(os.path.exists(self.arquivo("senha.txt")))

    def test_variavel_de_senha_unica_deixou_de_valer(self):
        app = montar({**self.ambiente, "CALENDARIO_SENHA": "senha-antiga-1"})
        abrir_banco(self.ambiente).criar_usuario("Gil", "gil@x.com", "gestor", "senha-longa-1")
        self.assertEqual(Navegador(app).entrar("senha-antiga-1", "gil@x.com")["status"], 401)
        self.assertEqual(Navegador(app).entrar("senha-longa-1", "gil@x.com")["status"], 303)

    def test_sessao_continua_valendo_depois_de_reiniciar(self):
        app = montar(self.ambiente)
        abrir_banco(self.ambiente).criar_usuario("Gil", "gil@x.com", "gestor", "senha-longa-1")
        navegador = Navegador(app)
        navegador.entrar("senha-longa-1", "gil@x.com")
        navegador.app = montar(self.ambiente)
        self.assertEqual(navegador.pedir("/")["status"], 200)


if __name__ == "__main__":
    unittest.main()
