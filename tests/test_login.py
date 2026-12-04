import unittest

from tests.test_web import EMAIL, BaseWeb, Navegador

SENHA_V = "senha-vend-1"
EMAIL_V = "vera@teste.local"


class Login(BaseWeb):
    def setUp(self):
        super().setUp()
        self.vendedor = self.banco.criar_usuario("Vera", EMAIL_V, "vendedor", SENHA_V)
        self.nav = Navegador(self.app, ip="10.0.0.9")

    def test_login_com_email_e_senha_do_usuario(self):
        r = self.nav.entrar(SENHA_V, EMAIL_V)
        self.assertEqual((r["status"], r["destino"]), (303, "/"))
        self.assertEqual(self.nav.pedir("/")["status"], 200)

    def test_mensagem_igual_para_email_inexistente_e_senha_errada(self):
        a = self.nav.entrar("errada-errada", EMAIL_V)
        b = self.nav.entrar("errada-errada", "ninguem@teste.local")
        self.assertEqual((a["status"], a["html"]), (b["status"], b["html"]))
        self.assertEqual(a["status"], 401)
        self.assertIn("E-mail ou senha incorretos.", a["html"])

    def test_senha_provisoria_obriga_trocar_antes_de_qualquer_tela(self):
        self.banco.trocar_senha(self.vendedor, "provisoria-99", provisoria=True)
        self.nav.entrar("provisoria-99", EMAIL_V)
        for caminho in ["/", "/clientes", "/atividades/nova"]:
            self.assertEqual(self.nav.pedir(caminho)["destino"], "/senha", caminho)
        self.assertEqual(self.nav.pedir("/senha")["status"], 200)

    def trocar(self, atual, nova, confirmacao=None):
        return self.nav.enviar("/senha", {
            "atual": atual, "nova": nova, "confirmacao": confirmacao or nova}, pagina="/senha")

    def test_trocar_senha_exige_atual_oito_caracteres_e_confirmacao(self):
        self.nav.entrar(SENHA_V, EMAIL_V)
        self.assertEqual(self.trocar("errada-errada", "nova-senha-123")["status"], 400)
        self.assertEqual(self.trocar(SENHA_V, "curta")["status"], 400)
        self.assertEqual(self.trocar(SENHA_V, "nova-senha-123", "outra-coisa-1")["status"], 400)
        self.assertEqual(self.banco.autenticar(EMAIL_V, SENHA_V)["id"], self.vendedor)

    def test_trocar_senha_provisoria_libera_o_acesso(self):
        self.banco.trocar_senha(self.vendedor, "provisoria-99", provisoria=True)
        self.nav.entrar("provisoria-99", EMAIL_V)
        self.assertEqual(self.trocar("provisoria-99", "provisoria-99")["status"], 400)
        self.assertEqual(self.trocar("provisoria-99", "definitiva-77")["status"], 303)
        self.assertEqual(self.nav.pedir("/")["status"], 200)
        self.assertEqual(self.banco.autenticar(EMAIL_V, "definitiva-77")["id"], self.vendedor)

    def test_cookie_com_id_adulterado_nao_vale(self):
        self.nav.entrar(SENHA_V, EMAIL_V)
        validade, _, versao, nonce, assinatura = self.nav.cookies["sessao"].split(".")
        self.nav.cookies["sessao"] = f"{validade}.{self.gestor}.{versao}.{nonce}.{assinatura}"
        self.assertEqual(self.nav.pedir("/")["destino"], "/entrar")

    def test_tela_de_entrada_pede_email_e_senha(self):
        html = self.nav.pedir("/entrar")["html"]
        self.assertIn('name="email"', html)
        self.assertIn('name="senha"', html)


if __name__ == "__main__":
    unittest.main()
