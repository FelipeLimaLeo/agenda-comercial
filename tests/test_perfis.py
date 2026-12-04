import re
import unittest

from tests.test_web import BaseWeb, Navegador

SENHA_V = "senha-vend-1"


class Perfis(BaseWeb):
    def setUp(self):
        super().setUp()
        self.vera = self.banco.criar_usuario("Vera", "vera@teste.local", "vendedor", SENHA_V)
        self.caio = self.banco.criar_usuario("Caio", "caio@teste.local", "vendedor", SENHA_V)
        self.nav_vera = Navegador(self.app, ip="10.0.0.20")
        self.nav_vera.entrar(SENHA_V, "vera@teste.local")
        self.prosper = self.banco.clientes()[0]["id"]

    def atividade(self, dono, titulo, data="2026-12-10", **extra):
        return self.banco.criar_atividade(self.prosper, titulo, data=data,
                                          colaborador_id=dono, **extra)

    def test_vendedor_nao_abre_telas_do_gestor(self):
        for caminho in ["/clientes", "/equipe", "/atividades/nova"]:
            self.assertEqual(self.nav_vera.pedir(caminho)["status"], 403, caminho)

    def test_vendedor_nao_altera_cadastros_nem_atividades(self):
        suas = self.atividade(self.vera, "Dela")
        casos = [
            ("/clientes", {"nome": "X", "cor": "#112233"}),
            ("/equipe", {"nome": "X", "email": "x@x.com", "perfil": "gestor"}),
            ("/atividades/nova", {"cliente_id": self.prosper, "titulo": "X"}),
            (f"/atividades/{suas}", {"cliente_id": self.prosper, "titulo": "Mudou"}),
            (f"/atividades/{suas}/excluir", {}),
        ]
        for caminho, dados in casos:
            self.assertEqual(self.nav_vera.enviar(caminho, dados)["status"], 403, caminho)
        self.assertEqual(self.banco.atividade(suas)["titulo"], "Dela")
        self.assertEqual(len(self.banco.clientes()), 1)

    def test_vendedor_ve_so_as_suas_mesmo_pedindo_outro_filtro(self):
        self.atividade(self.vera, "Tarefa da Vera")
        self.atividade(self.caio, "Tarefa do Caio")
        for consulta in ["", f"&colaborador={self.caio}", "&colaborador="]:
            html = self.nav_vera.pedir("/?mes=2026-12" + consulta)["html"]
            self.assertIn("Tarefa da Vera", html, consulta)
            self.assertNotIn("Tarefa do Caio", html, consulta)

    def test_vendedor_abrindo_atividade_de_outro_recebe_404(self):
        dele = self.atividade(self.caio, "Do Caio")
        sem_dono = self.atividade(None, "Sem dono")
        self.assertEqual(self.nav_vera.pedir(f"/atividades/{dele}")["status"], 404)
        self.assertEqual(self.nav_vera.pedir(f"/atividades/{sem_dono}")["status"], 404)
        propria = self.atividade(self.vera, "Dela")
        self.assertEqual(self.nav_vera.pedir(f"/atividades/{propria}")["status"], 200)

    def test_vendedor_muda_situacao_da_propria_e_nao_da_alheia(self):
        propria = self.atividade(self.vera, "Dela")
        alheia = self.atividade(self.caio, "Do Caio")
        r = self.nav_vera.enviar(f"/atividades/{propria}/situacao", {"status": "andamento"})
        self.assertEqual(r["status"], 303)
        self.assertEqual(self.banco.atividade(propria)["status"], "andamento")
        r = self.nav_vera.enviar(f"/atividades/{alheia}/situacao", {"status": "concluida"})
        self.assertEqual(r["status"], 404)
        self.assertEqual(self.banco.atividade(alheia)["status"], "pendente")
        r = self.nav_vera.enviar(f"/atividades/{propria}/situacao", {"status": "invalida"})
        self.assertEqual(r["status"], 400)

    def test_gestor_muda_situacao_de_qualquer_uma(self):
        alheia = self.atividade(self.caio, "Do Caio")
        self.equipe.enviar(f"/atividades/{alheia}/situacao", {"status": "concluida"})
        self.assertEqual(self.banco.atividade(alheia)["status"], "concluida")

    def test_usuario_desativado_com_sessao_aberta_e_barrado_na_proxima_requisicao(self):
        self.assertEqual(self.nav_vera.pedir("/")["status"], 200)
        self.banco.remover_colaborador(self.vera)
        r = self.nav_vera.pedir("/")
        self.assertEqual((r["status"], r["destino"]), (303, "/entrar"))

    def test_painel_aguardando_e_atalhos_so_para_gestor(self):
        self.atividade(None, "Na fila")
        gestor = self.equipe.pedir("/?mes=2026-12")["html"]
        vendedor = self.nav_vera.pedir("/?mes=2026-12")["html"]
        self.assertIn("Aguardando direcionamento", gestor)
        self.assertNotIn("Aguardando direcionamento", vendedor)
        self.assertNotIn("Na fila", vendedor)
        for link in ['href="/clientes"', 'href="/equipe"', 'href="/atividades/nova"']:
            self.assertIn(link, gestor)
            self.assertNotIn(link, vendedor)

    def criar_pelo_gestor(self, **extra):
        dados = {"nome": "Nova", "email": "nova@teste.local", "perfil": "vendedor",
                 "participa": "1", **extra}
        return self.equipe.enviar("/equipe", dados, pagina="/equipe")

    def test_senha_provisoria_aparece_uma_vez_e_obriga_a_troca(self):
        r = self.criar_pelo_gestor()
        self.assertEqual(r["status"], 200)
        provisoria = re.search(r'<code class="provisoria">([^<]+)</code>', r["html"]).group(1)
        self.assertNotIn(provisoria, self.equipe.pedir("/equipe")["html"])
        novo = Navegador(self.app, ip="10.0.0.30")
        self.assertEqual(novo.entrar(provisoria, "nova@teste.local")["status"], 303)
        self.assertEqual(novo.pedir("/")["destino"], "/senha")

    def test_criar_usuario_recusa_dados_invalidos_e_mostra_o_motivo(self):
        r = self.criar_pelo_gestor(email="sem-arroba")
        self.assertEqual(r["status"], 400)
        self.assertIn("E-mail inválido.", r["html"])
        r = self.criar_pelo_gestor(perfil="chefe")
        self.assertEqual(r["status"], 400)

    def test_gestor_altera_acesso_e_redefine_senha(self):
        self.equipe.enviar(f"/equipe/{self.vera}", {
            "email": "vera.nova@teste.local", "perfil": "vendedor"}, pagina="/equipe")
        u = self.banco.usuario(self.vera)
        self.assertEqual((u["email"], u["participa_rodizio"]), ("vera.nova@teste.local", 0))
        r = self.equipe.enviar(f"/equipe/{self.vera}/senha", {}, pagina="/equipe")
        provisoria = re.search(r'<code class="provisoria">([^<]+)</code>', r["html"]).group(1)
        self.assertEqual(self.banco.autenticar("vera.nova@teste.local", provisoria)["id"], self.vera)
        self.assertEqual(self.banco.usuario(self.vera)["senha_provisoria"], 1)

    def test_gestor_nao_remove_a_si_mesmo_nem_o_ultimo_gestor(self):
        r = self.equipe.enviar(f"/equipe/{self.gestor}/remover", {}, pagina="/equipe")
        self.assertEqual(r["status"], 400)
        self.assertEqual(self.banco.usuario(self.gestor)["ativo"], 1)

    def test_remover_vendedor_devolve_as_abertas_para_a_fila(self):
        aberta = self.atividade(self.vera, "Aberta")
        self.equipe.enviar(f"/equipe/{self.vera}/remover", {}, pagina="/equipe")
        self.assertIsNone(self.banco.atividade(aberta)["colaborador_id"])


if __name__ == "__main__":
    unittest.main()
