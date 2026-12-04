import datetime
import json
import os
import stat
import tempfile
import unittest

from cryptography.fernet import Fernet

from calendario.agendas import Conexao
from calendario.cofre import Cofre, carregar_cofre
from calendario.integracoes import carregar_integracoes
from calendario.web import criar_app
from tests.falso import ProvedorFalso
from tests.test_banco import Base
from tests.test_web import BaseWeb, Navegador

AGORA = datetime.datetime(2026, 12, 1, 12, 0, tzinfo=datetime.timezone.utc)


def bruto(caminho):
    with open(caminho, "rb") as arquivo:
        return arquivo.read()


class CofreEIntegracoes(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.pasta = pasta.name

    def test_cifra_e_decifra_e_o_cifrado_nao_mostra_o_texto(self):
        cofre = Cofre(Fernet.generate_key())
        token = cofre.cifrar("REFRESH-SECRETO")
        self.assertNotIn("REFRESH-SECRETO", token)
        self.assertEqual(cofre.decifrar(token), "REFRESH-SECRETO")

    def test_chave_do_arquivo_e_privada_e_vale_apos_reabrir(self):
        token = carregar_cofre(__import__("pathlib").Path(self.pasta)).cifrar("segredo")
        caminho = os.path.join(self.pasta, "chave_cofre.txt")
        self.assertEqual(stat.S_IMODE(os.stat(caminho).st_mode), 0o600)
        outro = carregar_cofre(__import__("pathlib").Path(self.pasta))
        self.assertEqual(outro.decifrar(token), "segredo")

    def test_chave_errada_nao_decifra(self):
        token = Cofre(Fernet.generate_key()).cifrar("x")
        with self.assertRaises(ValueError):
            Cofre(Fernet.generate_key()).decifrar(token)

    def test_sem_arquivo_de_integracoes_nao_ha_provedores(self):
        self.assertEqual(carregar_integracoes(__import__("pathlib").Path(self.pasta)), {})

    def test_le_integracoes_e_recusa_json_quebrado_sem_vazar_o_conteudo(self):
        import pathlib
        pasta = pathlib.Path(self.pasta)
        (pasta / "integracoes.json").write_text(json.dumps({"google": {"client_secret": "SEGREDO-X"}}))
        self.assertEqual(carregar_integracoes(pasta)["google"]["client_secret"], "SEGREDO-X")
        (pasta / "integracoes.json").write_text('{"google": SEGREDO-X')
        with self.assertRaises(ValueError) as erro:
            carregar_integracoes(pasta)
        self.assertNotIn("SEGREDO-X", str(erro.exception))


class Armazenamento(Base):
    def setUp(self):
        super().setUp()
        self.cofre = Cofre(Fernet.generate_key())
        self.ana = self.banco.criar_colaborador("Ana")
        self.conexao = Conexao("falso", "ana@falso.example", "REFRESH-SECRETO", {"calendario_id": "c1"})

    def test_guarda_cifrado_e_devolve_decifrado(self):
        self.banco.salvar_agenda(self.ana, self.conexao, self.cofre)
        self.assertNotIn(b"REFRESH-SECRETO", bruto(self.caminho))
        publico = self.banco.agenda_do(self.ana)
        self.assertEqual((publico["provedor"], publico["email_conta"], publico["reconectar"]),
                         ("falso", "ana@falso.example", 0))
        self.assertNotIn("refresh", str(publico).lower())
        self.assertEqual(self.banco.conexao_do(self.ana, self.cofre), self.conexao)

    def test_uma_agenda_por_pessoa_reconectar_substitui_e_limpa_o_alerta(self):
        self.banco.salvar_agenda(self.ana, self.conexao, self.cofre)
        self.banco.marcar_agenda(self.ana, reconectar=True, erro="revogada")
        self.assertEqual(self.banco.agenda_do(self.ana)["reconectar"], 1)
        nova = Conexao("falso", "ana2@falso.example", "OUTRO", {})
        self.banco.salvar_agenda(self.ana, nova, self.cofre)
        agenda = self.banco.agenda_do(self.ana)
        self.assertEqual((agenda["email_conta"], agenda["reconectar"], agenda["ultimo_erro"]),
                         ("ana2@falso.example", 0, ""))

    def test_remover_agenda(self):
        self.banco.salvar_agenda(self.ana, self.conexao, self.cofre)
        self.banco.remover_agenda(self.ana)
        self.assertIsNone(self.banco.agenda_do(self.ana))

    def test_so_quem_tem_agenda_entra_na_fila_quando_exigido(self):
        bia = self.banco.criar_colaborador("Bia")
        self.banco.salvar_agenda(bia, self.conexao, self.cofre)
        self.assertEqual([u["id"] for u in self.banco.fila(exigir_agenda=True)], [bia])
        self.assertEqual(len(self.banco.fila()), 2)

    def test_estado_oauth_e_de_uso_unico(self):
        estado = self.banco.criar_estado_oauth(self.ana, AGORA)
        self.assertTrue(self.banco.consumir_estado_oauth(estado, self.ana, AGORA))
        self.assertFalse(self.banco.consumir_estado_oauth(estado, self.ana, AGORA))

    def test_estado_oauth_expira_em_10_minutos_e_prende_ao_usuario(self):
        estado = self.banco.criar_estado_oauth(self.ana, AGORA)
        outro = self.banco.criar_colaborador("Bia")
        self.assertFalse(self.banco.consumir_estado_oauth(estado, outro, AGORA))
        depois = AGORA + datetime.timedelta(minutes=11)
        self.assertFalse(self.banco.consumir_estado_oauth(estado, self.ana, depois))
        self.assertFalse(self.banco.consumir_estado_oauth("inventado", self.ana, AGORA))


class Telas(BaseWeb):
    def setUp(self):
        super().setUp()
        self.falso = ProvedorFalso()
        self.cofre = Cofre(Fernet.generate_key())
        self.app = criar_app(self.banco, b"segredo-de-teste", lancar=lambda f: f(),
                             provedores={"falso": self.falso}, cofre=self.cofre)
        self.equipe = Navegador(self.app)
        self.equipe.entrar()
        self.vera = self.banco.criar_usuario("Vera", "vera@teste.local", "vendedor", "senha-vend-1")
        self.nav = Navegador(self.app, ip="10.0.0.70")
        self.nav.entrar("senha-vend-1", "vera@teste.local")

    def conectar(self, nav=None, codigo="vera"):
        nav = nav or self.nav
        r = nav.pedir("/agenda/conectar/falso")
        estado = r["destino"].split("state=")[1]
        return nav.pedir(f"/agenda/retorno/falso?code={codigo}&state={estado}")

    def test_pagina_oferece_so_os_provedores_configurados(self):
        html = self.nav.pedir("/agenda")["html"]
        self.assertIn("/agenda/conectar/falso", html)
        self.assertNotIn("/agenda/conectar/google", html)
        self.assertEqual(self.nav.pedir("/agenda/conectar/google")["status"], 404)

    def test_conectar_leva_ao_provedor_com_estado_e_o_retorno_grava_cifrado(self):
        r = self.nav.pedir("/agenda/conectar/falso")
        self.assertEqual(r["status"], 303)
        self.assertTrue(r["destino"].startswith("https://falso.example/autorizar?state="))
        r = self.conectar()
        self.assertEqual((r["status"], r["destino"]), (303, "/agenda"))
        self.assertEqual(self.banco.agenda_do(self.vera)["email_conta"], "vera@falso.example")
        self.assertNotIn(b"REFRESH-SECRETO", bruto(self.caminho))
        self.assertIn("vera@falso.example", self.nav.pedir("/agenda")["html"])

    def test_retorno_com_estado_invalido_da_400_e_nada_e_gravado(self):
        r = self.nav.pedir("/agenda/retorno/falso?code=vera&state=inventado")
        self.assertEqual(r["status"], 400)
        self.assertIsNone(self.banco.agenda_do(self.vera))

    def test_estado_de_outro_usuario_nao_vale(self):
        r = self.nav.pedir("/agenda/conectar/falso")
        estado = r["destino"].split("state=")[1]
        r = self.equipe.pedir(f"/agenda/retorno/falso?code=gestor&state={estado}")
        self.assertEqual(r["status"], 400)
        self.assertIsNone(self.banco.agenda_do(self.gestor))
        self.assertIsNone(self.banco.agenda_do(self.vera))

    def test_provedor_recusa_o_codigo_e_nada_e_gravado(self):
        r = self.conectar(codigo="ruim")
        self.assertEqual(r["status"], 400)
        self.assertIsNone(self.banco.agenda_do(self.vera))

    def test_retorno_exige_login(self):
        r = self.visitante.pedir("/agenda/retorno/falso?code=x&state=y")
        self.assertEqual((r["status"], r["destino"]), (303, "/entrar"))

    def test_desconectar(self):
        self.conectar()
        self.nav.enviar("/agenda/desconectar", {}, pagina="/agenda")
        self.assertIsNone(self.banco.agenda_do(self.vera))

    def test_agenda_no_menu_de_todos(self):
        self.assertIn('href="/agenda"', self.nav.pedir("/")["html"])
        self.assertIn('href="/agenda"', self.equipe.pedir("/")["html"])


if __name__ == "__main__":
    unittest.main()
