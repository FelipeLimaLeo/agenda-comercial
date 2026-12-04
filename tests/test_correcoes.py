"""Correções pedidas pela revisão final (I1 a I6): cada teste falhou antes do conserto."""
import datetime
import http.client
import unittest
from unittest import mock

from cryptography.fernet import Fernet

from calendario.agendas import Conexao, EventoNaoEncontrado
from calendario.cofre import Cofre
from calendario.provedores.google import Google
from calendario.provedores.microsoft import Microsoft
from calendario.rodizio import ConsultaFalhou, distribuir
from calendario.sincronia import ocupacao_da_agenda, sincronizar
from calendario.transporte import pedir
from calendario.web import criar_app
from tests.falso import ProvedorFalso
from tests.test_banco import Base
from tests.test_web import BaseWeb, Navegador
from tests.transporte_falso import Transporte

DT = datetime.datetime
AGORA = DT(2026, 12, 1, 12, 0)


class ComAgendas(BaseWeb):
    """Aplicação com provedor falso, relógio fixo e rodízio na hora."""

    def setUp(self):
        super().setUp()
        self.falso = ProvedorFalso()
        self.cofre = Cofre(Fernet.generate_key())
        self.app = criar_app(self.banco, b"segredo-de-teste", relogio=lambda: AGORA,
                             lancar=lambda f: f(), provedores={"falso": self.falso},
                             cofre=self.cofre)
        self.equipe = Navegador(self.app)
        self.equipe.entrar()
        self.visitante = Navegador(self.app, ip="10.0.0.2")
        self.ana = self.conectada("Ana")
        self.bia = self.conectada("Bia")
        self.endereco = "/pedido/" + self.prosper["token"]
        self.dados = {"titulo": "Preciso", "solicitante": "Carlos", "data": "2026-12-10", "hora": "10:00"}

    def conectada(self, nome, extras=None):
        ident = self.banco.criar_colaborador(nome)
        self.banco.salvar_agenda(ident, Conexao("falso", f"{nome.lower()}@falso.example", "REFRESH",
                                                extras or {}), self.cofre)
        return ident


class I1CriacaoComConflito(ComAgendas):
    def nova(self, dono, **extra):
        return self.equipe.enviar("/atividades/nova", {
            "cliente_id": self.prosper["id"], "titulo": "Reunião X", "data": "2026-12-10",
            "hora": "10:30", "duracao_min": "60", "colaborador_id": dono, **extra})

    def total(self):
        return len(self.banco.atividades_entre("2026-01-01", "2030-12-31"))

    def test_responsavel_ocupado_no_sistema_pede_confirmacao_e_nada_e_salvo(self):
        self.banco.criar_atividade(self.prosper["id"], "Já marcada", data="2026-12-10",
                                   hora="10:00", colaborador_id=self.ana)
        antes = self.total()
        r = self.nova(self.ana)
        self.assertEqual(r["status"], 409)
        self.assertIn("já tem compromisso", r["html"])
        self.assertEqual(self.total(), antes)
        self.assertEqual(self.nova(self.ana, confirmar="1")["status"], 303)
        self.assertEqual(self.total(), antes + 1)

    def test_responsavel_ocupado_na_agenda_externa_tambem_pede_confirmacao(self):
        self.falso.ocupados = {"ana@falso.example"}
        self.assertEqual(self.nova(self.ana)["status"], 409)

    def test_agenda_fora_do_ar_nao_e_presumida_livre(self):
        self.falso.falhas = {"ana@falso.example"}
        r = self.nova(self.ana)
        self.assertEqual(r["status"], 409)
        self.assertIn("Não foi possível conferir a agenda", r["html"])

    def test_responsavel_livre_ou_sem_responsavel_salva_direto(self):
        self.assertEqual(self.nova(self.ana)["status"], 303)
        self.assertEqual(self.nova("", hora="15:00")["status"], 303)


class I2EventosQueSumiramOuMudaramDeAgenda(Base):
    def setUp(self):
        super().setUp()
        self.falso = ProvedorFalso()
        self.provedores = {"falso": self.falso}
        self.cofre = Cofre(Fernet.generate_key())
        self.ana = self.conectada("Ana", "A")
        self.bia = self.conectada("Bia", "B")

    def conectada(self, nome, calendario):
        ident = self.banco.criar_colaborador(nome)
        self.banco.salvar_agenda(ident, Conexao("falso", f"{nome.lower()}@falso.example", "R",
                                                {"calendario_id": calendario}), self.cofre)
        return ident

    def atividade(self):
        return self.banco.criar_atividade(self.prosper["id"], "Reunião", data="2026-12-10",
                                          hora="10:00", colaborador_id=self.ana)

    def sync(self, ident):
        sincronizar(self.banco, self.provedores, self.cofre, ident)

    def test_evento_apagado_na_agenda_e_criado_de_novo_na_proxima_atualizacao(self):
        ident = self.atividade()
        self.sync(ident)
        self.falso.inexistentes = {"ev1"}
        self.banco.atualizar_atividade(ident, hora="11:00")
        self.sync(ident)
        self.assertEqual([c[1] for c in self.falso.criados], ["ev1", "ev2"])
        evento = self.banco.evento_da(ident)
        self.assertEqual((evento["estado"], evento["evento_id"]), ("ok", "ev2"))

    def test_evento_antigo_e_apagado_na_agenda_em_que_foi_criado(self):
        ident = self.atividade()
        self.sync(ident)
        self.assertEqual(self.banco.evento_da(ident)["ref"], "A")
        # a pessoa reconecta e o provedor cria uma agenda nova ("A2")
        self.banco.salvar_agenda(self.ana, Conexao("falso", "ana@falso.example", "R",
                                                   {"calendario_id": "A2"}), self.cofre)
        self.banco.atualizar_atividade(ident, colaborador_id=self.bia)
        self.sync(ident)
        self.assertEqual(self.falso.agendas_usadas[-2:], [("apagar", "ev1", "A"), ("criar", "ev2", "B")])


class I3ErrosInesperadosNaoParamOTudo(Base):
    def setUp(self):
        super().setUp()
        self.falso = ProvedorFalso()
        self.provedores = {"falso": self.falso}
        self.cofre = Cofre(Fernet.generate_key())
        self.ana = self.conectada("Ana")
        self.bia = self.conectada("Bia")

    def conectada(self, nome):
        ident = self.banco.criar_colaborador(nome)
        self.banco.salvar_agenda(ident, Conexao("falso", f"{nome.lower()}@falso.example", "R", {}), self.cofre)
        return ident

    def pedido(self):
        return self.banco.criar_atividade(self.prosper["id"], "Pedido", data="2026-12-10", hora="10:00")

    def test_rodizio_pula_quem_levanta_erro_inesperado(self):
        def agenda(usuario, inicio, fim):
            if usuario["id"] == self.ana:
                raise ValueError("estourou")
            return False
        with self.assertLogs("calendario", "WARNING"):
            r = distribuir(self.banco, self.pedido(), agenda, lambda: AGORA)
        self.assertEqual((r.colaborador_id, r.falhas), (self.bia, (self.ana,)))

    def test_chave_do_cofre_trocada_pula_a_pessoa_e_marca_o_erro(self):
        outro = Cofre(Fernet.generate_key())
        r = distribuir(self.banco, self.pedido(),
                       ocupacao_da_agenda(self.banco, self.provedores, outro), lambda: AGORA,
                       exigir_agenda=True)
        self.assertIsNone(r.colaborador_id)
        self.assertEqual(set(r.falhas), {self.ana, self.bia})
        self.assertTrue(self.banco.agenda_do(self.ana)["ultimo_erro"])

    def test_erro_inesperado_do_provedor_vira_falha_registrada(self):
        class Quebrado(ProvedorFalso):
            def ocupado(self, conexao, inicio, fim):
                raise AttributeError("corpo inesperado")
        ocupacao = ocupacao_da_agenda(self.banco, {"falso": Quebrado()}, self.cofre)
        with self.assertRaises(ConsultaFalhou):
            ocupacao({"id": self.ana}, DT(2026, 12, 10, 10), DT(2026, 12, 10, 11))
        self.assertTrue(self.banco.agenda_do(self.ana)["ultimo_erro"])

    def test_erro_inesperado_ao_enviar_evento_deixa_pendente(self):
        class Quebrado(ProvedorFalso):
            def criar_evento(self, conexao, evento):
                raise KeyError("calendario_id")
        ident = self.banco.criar_atividade(self.prosper["id"], "R", data="2026-12-10", hora="10:00",
                                           colaborador_id=self.ana)
        with self.assertLogs("calendario", "WARNING"):
            sincronizar(self.banco, {"falso": Quebrado()}, self.cofre, ident)
        self.assertEqual(self.banco.atividade(ident)["colaborador_id"], self.ana)
        self.assertEqual(self.banco.evento_da(ident)["estado"], "pendente")

    def test_transporte_trata_resposta_cortada_e_json_que_nao_e_objeto(self):
        with mock.patch("urllib.request.urlopen", side_effect=http.client.IncompleteRead(b"x")):
            with self.assertRaises(ConsultaFalhou):
                pedir("GET", "https://exemplo.invalid/")
        resposta = mock.MagicMock()
        resposta.__enter__.return_value = resposta
        resposta.status, resposta.read.return_value = 200, b"[1, 2]"
        with mock.patch("urllib.request.urlopen", return_value=resposta):
            self.assertEqual(pedir("GET", "https://exemplo.invalid/"), (200, {}))


class I2ProvedoresReconhecemEventoInexistente(unittest.TestCase):
    def test_google_404_e_410_na_atualizacao(self):
        from tests.test_google import API, CONFIG, TOKEN, conexao, renovado
        from calendario.agendas import Evento
        evento = Evento("T", "D", DT(2026, 12, 10, 10), DT(2026, 12, 10, 11), 30)
        for status in (404, 410):
            t = Transporte({("POST", TOKEN): renovado(),
                            ("PATCH", f"{API}/calendars/cal123/events/EV9"): (status, {})})
            with self.assertRaises(EventoNaoEncontrado):
                Google(CONFIG, t).atualizar_evento(conexao(), "EV9", evento)

    def test_microsoft_404_na_atualizacao(self):
        from tests.test_microsoft import CONFIG, GRAPH, TOKEN, conexao, renovado
        from calendario.agendas import Evento
        evento = Evento("T", "D", DT(2026, 12, 10, 10), DT(2026, 12, 10, 11), 30)
        t = Transporte({("POST", TOKEN): renovado(), ("PATCH", f"{GRAPH}/me/events/EV9"): (404, {})})
        with self.assertRaises(EventoNaoEncontrado):
            Microsoft(CONFIG, t).atualizar_evento(conexao(), "EV9", evento)


class I4GestorVeOsProblemasDeAgenda(ComAgendas):
    def test_vendedor_pulado_por_falha_aparece_para_o_gestor_mesmo_quando_outro_recebe(self):
        self.falso.falhas = {"ana@falso.example"}
        self.visitante.pedir(self.endereco, self.dados)
        self.assertEqual(self.banco.atividades_entre("2026-12-10", "2026-12-10")[0]["colaborador"], "Bia")
        calendario = self.equipe.pedir("/?mes=2026-12")["html"]
        self.assertIn("Atenção: agendas com problema", calendario)
        self.assertIn("Ana", calendario)
        self.assertIn("agenda com falha", self.equipe.pedir("/equipe")["html"])

    def test_autorizacao_revogada_aparece_como_reconectar(self):
        self.falso.reautorizar = {"ana@falso.example"}
        self.visitante.pedir(self.endereco, self.dados)
        self.assertIn("precisa reconectar", self.equipe.pedir("/?mes=2026-12")["html"])

    def test_sem_problemas_o_aviso_nao_aparece_e_vendedor_nao_o_ve(self):
        self.visitante.pedir(self.endereco, self.dados)
        self.assertNotIn("agendas com problema", self.equipe.pedir("/?mes=2026-12")["html"])
        self.falso.falhas = {"ana@falso.example"}
        self.visitante.pedir(self.endereco, {**self.dados, "hora": "15:00"})
        vera = self.banco.criar_usuario("Vera", "vera@teste.local", "vendedor", "senha-vend-1")
        nav = Navegador(self.app, ip="10.0.0.80")
        nav.entrar("senha-vend-1", "vera@teste.local")
        self.assertNotIn("agendas com problema", nav.pedir("/?mes=2026-12")["html"])

    def test_agenda_que_volta_ao_normal_some_do_aviso(self):
        self.falso.falhas = {"ana@falso.example"}
        self.visitante.pedir(self.endereco, self.dados)
        self.falso.falhas = set()
        self.visitante.pedir(self.endereco, {**self.dados, "hora": "15:00"})
        self.assertNotIn("agendas com problema", self.equipe.pedir("/?mes=2026-12")["html"])


class I5LimitesAtrasDeProxy(BaseWeb):
    def tentar(self, app, ip, quantas, **extra):
        nav = Navegador(app, ip=ip)
        for _ in range(quantas):
            r = nav.pedir("/entrar", {"email": "gestor@teste.local", "senha": "errada-errada"}, extra)
        return nav, r

    def com_proxy(self, confiar):
        return criar_app(self.banco, b"segredo-de-teste", lancar=lambda f: f(), confiar_proxy=confiar)

    def tentar_login(self, nav, extra):
        return nav.pedir("/entrar", {"email": "gestor@teste.local", "senha": "senha-de-teste"}, extra)

    def test_dez_erros_de_um_ip_nao_trancam_a_conta_para_os_outros(self):
        app = self.com_proxy(False)
        self.tentar(app, "10.1.0.1", 10)
        r = self.tentar_login(Navegador(app, ip="10.1.0.2"), {})
        self.assertEqual(r["status"], 303)

    def test_o_ip_que_errou_dez_vezes_fica_bloqueado(self):
        app = self.com_proxy(False)
        _, r = self.tentar(app, "10.1.0.1", 11)
        self.assertEqual(r["status"], 429)

    def test_ataque_distribuido_contra_uma_conta_e_barrado_no_limite_por_email(self):
        app = self.com_proxy(False)
        for i in range(100):
            Navegador(app, ip=f"10.2.{i // 250}.{i % 250 + 1}").pedir(
                "/entrar", {"email": "gestor@teste.local", "senha": "errada-errada"})
        r = self.tentar_login(Navegador(app, ip="10.3.0.1"), {})
        self.assertEqual(r["status"], 429)

    def test_atras_de_proxy_confiavel_cada_cliente_tem_o_proprio_limite(self):
        app = self.com_proxy(True)
        proxy = Navegador(app, ip="172.16.0.1")  # sempre o mesmo REMOTE_ADDR
        for _ in range(10):
            proxy.pedir("/entrar", {"email": "x@y.com", "senha": "errada-errada"},
                        {"HTTP_X_FORWARDED_FOR": "200.1.1.1"})
        bloqueado = proxy.pedir("/entrar", {"email": "x@y.com", "senha": "errada-errada"},
                                {"HTTP_X_FORWARDED_FOR": "200.1.1.1"})
        outro = Navegador(app, ip="172.16.0.1").pedir(
            "/entrar", {"email": "x@y.com", "senha": "errada-errada"},
            {"HTTP_X_FORWARDED_FOR": "200.9.9.9"})
        self.assertEqual((bloqueado["status"], outro["status"]), (429, 401))

    def test_usa_o_ultimo_endereco_do_cabecalho_e_nao_o_que_o_cliente_inventou(self):
        app = self.com_proxy(True)
        nav = Navegador(app, ip="172.16.0.1")
        for i in range(10):  # o cliente muda o começo do cabeçalho; o proxy acrescenta o IP real no fim
            nav.pedir("/entrar", {"email": "x@y.com", "senha": "errada-errada"},
                      {"HTTP_X_FORWARDED_FOR": f"1.2.3.{i}, 200.1.1.1"})
        r = nav.pedir("/entrar", {"email": "x@y.com", "senha": "errada-errada"},
                      {"HTTP_X_FORWARDED_FOR": "9.9.9.9, 200.1.1.1"})
        self.assertEqual(r["status"], 429)

    def test_sem_confiar_no_proxy_o_cabecalho_e_ignorado(self):
        app = self.com_proxy(False)
        nav = Navegador(app, ip="172.16.0.1")
        for i in range(10):
            nav.pedir("/entrar", {"email": "x@y.com", "senha": "errada-errada"},
                      {"HTTP_X_FORWARDED_FOR": f"1.2.3.{i}"})
        r = nav.pedir("/entrar", {"email": "x@y.com", "senha": "errada-errada"},
                      {"HTTP_X_FORWARDED_FOR": "8.8.8.8"})
        self.assertEqual(r["status"], 429)


class I6SessoesEReativacao(BaseWeb):
    def setUp(self):
        super().setUp()
        self.vera = self.banco.criar_usuario("Vera", "vera@teste.local", "vendedor", "senha-vend-1")
        self.nav = Navegador(self.app, ip="10.0.0.90")
        self.nav.entrar("senha-vend-1", "vera@teste.local")

    def test_redefinir_a_senha_encerra_as_sessoes_abertas(self):
        self.assertEqual(self.nav.pedir("/")["status"], 200)
        self.equipe.enviar(f"/equipe/{self.vera}/senha", {}, pagina="/equipe")
        r = self.nav.pedir("/")
        self.assertEqual((r["status"], r["destino"]), (303, "/entrar"))

    def test_trocar_a_propria_senha_nao_derruba_a_sessao(self):
        self.nav.enviar("/senha", {"atual": "senha-vend-1", "nova": "outra-senha-77",
                                   "confirmacao": "outra-senha-77"}, pagina="/senha")
        self.assertEqual(self.nav.pedir("/")["status"], 200)

    def test_removido_aparece_na_lista_e_pode_ser_reativado(self):
        self.equipe.enviar(f"/equipe/{self.vera}/remover", {}, pagina="/equipe")
        pagina = self.equipe.pedir("/equipe")["html"]
        self.assertIn("Removidos", pagina)
        self.assertIn(f"/equipe/{self.vera}/reativar", pagina)
        r = self.equipe.enviar(f"/equipe/{self.vera}/reativar", {}, pagina="/equipe")
        self.assertEqual(r["status"], 303)
        self.assertEqual(self.banco.autenticar("vera@teste.local", "senha-vend-1")["id"], self.vera)

    def test_reativado_volta_para_o_fim_da_fila(self):
        outro = self.banco.criar_colaborador("Caio")
        self.equipe.enviar(f"/equipe/{self.vera}/remover", {}, pagina="/equipe")
        self.equipe.enviar(f"/equipe/{self.vera}/reativar", {}, pagina="/equipe")
        self.assertEqual([u["id"] for u in self.banco.fila()], [outro, self.vera])

    def test_vendedor_nao_reativa(self):
        r = self.nav.enviar(f"/equipe/{self.vera}/reativar", {}, pagina="/")
        self.assertEqual(r["status"], 403)


if __name__ == "__main__":
    unittest.main()
