import io
import re
import unittest
from urllib.parse import urlencode, urlsplit
from wsgiref.util import setup_testing_defaults

from calendario.web import criar_app
from tests.test_banco import Base

SENHA = "senha-de-teste"
EMAIL = "gestor@teste.local"


class Navegador:
    """Chama a aplicação WSGI de verdade, guardando os cookies."""

    def __init__(self, app, ip="10.0.0.1"):
        self.app, self.ip, self.cookies = app, ip, {}

    def pedir(self, caminho, dados=None, extra=None):
        partes = urlsplit(caminho)
        corpo = urlencode(dados or {}, doseq=True).encode()
        env = {
            "PATH_INFO": partes.path, "QUERY_STRING": partes.query,
            "REQUEST_METHOD": "GET" if dados is None else "POST",
            "CONTENT_TYPE": "application/x-www-form-urlencoded",
            "CONTENT_LENGTH": str(len(corpo)), "wsgi.input": io.BytesIO(corpo),
            "REMOTE_ADDR": self.ip,
            "HTTP_COOKIE": "; ".join(f"{k}={v}" for k, v in self.cookies.items()),
        }
        env.update(extra or {})
        setup_testing_defaults(env)
        resposta = {}

        def iniciar(status, cabecalhos):
            resposta["status"] = int(status.split()[0])
            resposta["cabecalhos"] = cabecalhos

        resposta["html"] = b"".join(self.app(env, iniciar)).decode()
        resposta["destino"] = None
        for nome, valor in resposta["cabecalhos"]:
            if nome == "Set-Cookie":
                resposta["cookie"] = valor
                chave, conteudo = valor.split(";")[0].split("=", 1)
                if conteudo:
                    self.cookies[chave] = conteudo
                else:
                    self.cookies.pop(chave, None)
            if nome == "Location":
                resposta["destino"] = valor
        return resposta

    def entrar(self, senha=SENHA, email=EMAIL):
        return self.pedir("/entrar", {"email": email, "senha": senha})

    def csrf(self, pagina="/"):
        return re.search(r'name="csrf" value="([^"]+)"', self.pedir(pagina)["html"]).group(1)

    def enviar(self, caminho, dados, pagina="/"):
        return self.pedir(caminho, {**dados, "csrf": self.csrf(pagina)})


class BaseWeb(Base):
    def setUp(self):
        super().setUp()
        self.gestor = self.banco.criar_usuario(
            "Gestor", EMAIL, "gestor", SENHA, participa_rodizio=False)
        # Nos testes o rodízio roda na hora, sem threads que sobrevivam ao banco temporário.
        self.app = criar_app(self.banco, b"segredo-de-teste", lancar=lambda f: f())
        self.equipe = Navegador(self.app)
        self.equipe.entrar()
        self.visitante = Navegador(self.app, ip="10.0.0.2")

    def nomes(self):
        return [c["nome"] for c in self.banco.colaboradores()]


class Acesso(BaseWeb):
    def test_sem_login_as_telas_da_equipe_mandam_para_entrar(self):
        for caminho in ["/", "/clientes", "/equipe", "/atividades/nova", "/atividades/1"]:
            r = self.visitante.pedir(caminho)
            self.assertEqual((r["status"], r["destino"]), (303, "/entrar"), caminho)

    def test_sem_login_nao_da_para_alterar_nada(self):
        r = self.visitante.pedir("/equipe", {"nome": "Intruso"})
        self.assertEqual(r["destino"], "/entrar")
        self.assertEqual(self.nomes(), ["Gestor"])

    def test_senha_errada_nao_entra(self):
        r = self.visitante.entrar("errada")
        self.assertEqual(r["status"], 401)
        self.assertEqual(self.visitante.pedir("/")["destino"], "/entrar")

    def test_muitas_tentativas_bloqueiam_ate_a_senha_certa(self):
        for _ in range(10):
            self.visitante.entrar("errada")
        self.assertEqual(self.visitante.entrar()["status"], 429)

    def test_cookie_forjado_nao_vale(self):
        self.visitante.cookies["sessao"] = "9999999999.abc.deadbeef"
        self.assertEqual(self.visitante.pedir("/")["destino"], "/entrar")

    def test_cookie_e_protegido_e_marcado_seguro_em_https(self):
        r = self.visitante.pedir("/entrar", {"email": EMAIL, "senha": SENHA},
                                 {"HTTP_X_FORWARDED_PROTO": "https"})
        for marca in ["HttpOnly", "SameSite=Lax", "Secure"]:
            self.assertIn(marca, r["cookie"])

    def test_post_sem_csrf_e_recusado(self):
        r = self.equipe.pedir("/equipe", {"nome": "Ana"})
        self.assertEqual(r["status"], 403)
        self.assertEqual(self.nomes(), ["Gestor"])

    def test_head_responde_como_get_mas_sem_corpo(self):
        r = self.visitante.pedir("/entrar", extra={"REQUEST_METHOD": "HEAD"})
        self.assertEqual((r["status"], r["html"]), (200, ""))

    def test_sair_encerra_a_sessao(self):
        self.equipe.enviar("/sair", {})
        self.assertEqual(self.equipe.pedir("/")["destino"], "/entrar")


class Calendario(BaseWeb):
    def test_atividade_aparece_na_cor_do_cliente_com_responsavel(self):
        ana = self.banco.criar_colaborador("Ana")
        self.banco.criar_atividade(self.prosper["id"], "Fechar balanço",
                                   data="2026-12-10", colaborador_id=ana)
        html = self.equipe.pedir("/?mes=2026-12")["html"]
        self.assertIn("Dezembro 2026", html)
        self.assertRegex(html, r'style="--cor:#B3A369;--texto:#000000"[^>]*>.*?Fechar balanço')
        self.assertIn("Ana", html)

    def test_filtro_por_colaborador(self):
        ana = self.banco.criar_colaborador("Ana")
        bia = self.banco.criar_colaborador("Bia")
        for dono, titulo in [(ana, "Tarefa da Ana"), (bia, "Tarefa da Bia")]:
            self.banco.criar_atividade(self.prosper["id"], titulo,
                                       data="2026-12-10", colaborador_id=dono)
        html = self.equipe.pedir(f"/?mes=2026-12&colaborador={ana}&cliente=")["html"]
        self.assertIn("Tarefa da Ana", html)
        self.assertNotIn("Tarefa da Bia", html)

    def test_parametros_estranhos_nao_quebram(self):
        for consulta in ["mes=abc", "mes=2026-13", "mes=0000-01", "cliente=x", "colaborador=-1"]:
            self.assertEqual(self.equipe.pedir("/?" + consulta)["status"], 200, consulta)

    def test_texto_digitado_nao_vira_html(self):
        self.banco.criar_atividade(self.prosper["id"], "<script>alert(1)</script>")
        html = self.equipe.pedir("/")["html"]
        self.assertNotIn("<script>alert", html)
        self.assertIn("&lt;script&gt;", html)

    def test_criar_direcionar_concluir_e_excluir(self):
        ana = self.banco.criar_colaborador("Ana")
        r = self.equipe.enviar("/atividades/nova", {
            "cliente_id": self.prosper["id"], "titulo": "Reunião",
            "data": "", "colaborador_id": ""})
        self.assertEqual(r["status"], 303)
        (a,) = self.banco.aguardando()

        self.equipe.enviar(f"/atividades/{a['id']}", {
            "cliente_id": self.prosper["id"], "titulo": "Reunião",
            "data": "2026-12-20", "colaborador_id": ana, "status": "concluida"})
        a = self.banco.atividade(a["id"])
        self.assertEqual((a["colaborador"], a["data"], a["status"]),
                         ("Ana", "2026-12-20", "concluida"))

        self.equipe.enviar(f"/atividades/{a['id']}/excluir", {})
        self.assertIsNone(self.banco.atividade(a["id"]))

    def test_erro_mostra_mensagem_e_mantem_o_que_foi_digitado(self):
        r = self.equipe.enviar("/atividades/nova", {
            "cliente_id": self.prosper["id"], "titulo": "",
            "descricao": "não quero perder isto"})
        self.assertEqual(r["status"], 400)
        self.assertIn("Preencha o campo título", r["html"])
        self.assertIn("não quero perder isto", r["html"])

    def test_atividade_inexistente_e_pagina_desconhecida(self):
        self.assertEqual(self.equipe.pedir("/atividades/999")["status"], 404)
        self.assertEqual(self.equipe.pedir("/nada")["status"], 404)


class Cadastros(BaseWeb):
    def test_cadastrar_cliente_com_cor_e_mostrar_link_de_pedido(self):
        self.equipe.enviar("/clientes", {"nome": "Outro", "cor": "#112233"})
        html = self.equipe.pedir("/clientes")["html"]
        self.assertIn("Outro", html)
        self.assertIn("/pedido/" + self.prosper["token"], html)

    def test_trocar_cor_do_cliente(self):
        self.equipe.enviar(f"/clientes/{self.prosper['id']}",
                           {"nome": "Prosper Capital", "cor": "#092613"})
        self.assertEqual(self.banco.cliente(self.prosper["id"])["cor"], "#092613")

    def test_cadastrar_e_remover_colaborador(self):
        self.equipe.enviar("/equipe", {"nome": "Ana", "email": "ana@teste.local",
                                       "perfil": "vendedor", "participa": "1"})
        (ana,) = [c for c in self.banco.colaboradores() if c["nome"] == "Ana"]
        self.equipe.enviar(f"/equipe/{ana['id']}/remover", {})
        self.assertEqual(self.nomes(), ["Gestor"])


class PedidoDoCliente(BaseWeb):
    def endereco(self):
        return "/pedido/" + self.prosper["token"]

    def test_formulario_abre_sem_login_e_nao_expoe_dados_internos(self):
        self.banco.criar_colaborador("Ana Interna")
        self.banco.criar_atividade(self.prosper["id"], "Tarefa interna")
        r = self.visitante.pedir(self.endereco())
        self.assertEqual(r["status"], 200)
        self.assertIn("Prosper Capital", r["html"])
        self.assertNotIn("Ana Interna", r["html"])
        self.assertNotIn("Tarefa interna", r["html"])

    def test_pedido_cai_na_fila_com_a_cor_do_cliente(self):
        r = self.visitante.pedir(self.endereco(), {
            "titulo": "Preciso do relatório", "descricao": "até sexta",
            "solicitante": "Carlos", "contato": "11 99999-0000", "data": "2030-01-07",
            "hora": "10:00",
            "colaborador_id": "1", "status": "concluida"})
        self.assertEqual(r["status"], 303)
        self.assertEqual(self.visitante.pedir(r["destino"])["status"], 200)
        (a,) = self.banco.aguardando()
        self.assertEqual(
            (a["titulo"], a["solicitante"], a["data"], a["cor"], a["status"]),
            ("Preciso do relatório", "Carlos", "2030-01-07", "#B3A369", "pendente"))
        self.assertIsNone(a["colaborador_id"])

    def test_nome_e_obrigatorio(self):
        r = self.visitante.pedir(self.endereco(), {"titulo": "X", "solicitante": ""})
        self.assertEqual(r["status"], 400)
        self.assertEqual(self.banco.aguardando(), [])

    def test_link_errado(self):
        self.assertEqual(self.visitante.pedir("/pedido/errado")["status"], 404)

    def test_robo_que_preenche_campo_escondido_e_ignorado(self):
        self.visitante.pedir(self.endereco(), {
            "titulo": "spam", "solicitante": "bot", "site": "http://spam"})
        self.assertEqual(self.banco.aguardando(), [])

    def test_limite_de_pedidos_em_sequencia(self):
        dados = {"titulo": "X", "solicitante": "Y", "data": "2030-01-07", "hora": "10:00"}
        for _ in range(20):
            self.assertEqual(self.visitante.pedir(self.endereco(), dados)["status"], 303)
        self.assertEqual(self.visitante.pedir(self.endereco(), dados)["status"], 429)
        self.assertEqual(len(self.banco.aguardando()), 20)

    def test_envio_gigante_e_recusado(self):
        r = self.visitante.pedir(self.endereco(), {"titulo": "x" * 100_000})
        self.assertEqual(r["status"], 413)


if __name__ == "__main__":
    unittest.main()
