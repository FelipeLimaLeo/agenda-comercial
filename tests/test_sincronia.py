import datetime
import unittest

from cryptography.fernet import Fernet

from calendario.agendas import Conexao, Evento
from calendario.cofre import Cofre
from calendario.rodizio import distribuir
from calendario.sincronia import ocupacao_da_agenda, sincronizar, sincronizar_exclusao
from calendario.web import criar_app
from tests.falso import ProvedorFalso
from tests.test_banco import Base
from tests.test_web import BaseWeb, Navegador

DT = datetime.datetime
AGORA = DT(2026, 12, 1, 12, 0)


class Sincronia(Base):
    def setUp(self):
        super().setUp()
        self.falso = ProvedorFalso()
        self.provedores = {"falso": self.falso}
        self.cofre = Cofre(Fernet.generate_key())
        self.ana = self.conectada("Ana")
        self.bia = self.conectada("Bia")

    def conectada(self, nome):
        ident = self.banco.criar_colaborador(nome)
        self.banco.salvar_agenda(
            ident, Conexao("falso", f"{nome.lower()}@falso.example", "REFRESH", {}), self.cofre)
        return ident

    def atividade(self, dono=None, hora="10:00", **extra):
        return self.banco.criar_atividade(
            self.prosper["id"], "Reunião", data="2026-12-10", hora=hora, solicitante="Carlos",
            contato="11 9999", descricao="Detalhes", colaborador_id=dono or self.ana, **extra)

    def sync(self, ident):
        sincronizar(self.banco, self.provedores, self.cofre, ident)

    def test_atribuir_cria_evento_com_titulo_horario_e_lembrete_de_30_min(self):
        ident = self.atividade()
        self.sync(ident)
        (email, evento_id, evento), = self.falso.criados
        self.assertEqual((email, evento_id), ("ana@falso.example", "ev1"))
        self.assertEqual(evento.titulo, "Prosper Capital: Reunião")
        self.assertEqual((evento.inicio, evento.fim), (DT(2026, 12, 10, 10), DT(2026, 12, 10, 11)))
        self.assertEqual(evento.lembrete_min, 30)
        for trecho in ["Carlos", "11 9999", "Detalhes"]:
            self.assertIn(trecho, evento.descricao)
        self.assertEqual(self.banco.evento_da(ident)["estado"], "ok")

    def test_mudar_horario_atualiza_o_mesmo_evento(self):
        ident = self.atividade()
        self.sync(ident)
        self.banco.atualizar_atividade(ident, hora="11:00")
        self.sync(ident)
        self.assertEqual(len(self.falso.criados), 1)
        email, evento_id, evento = self.falso.atualizados[0]
        self.assertEqual((email, evento_id, evento.inicio), ("ana@falso.example", "ev1", DT(2026, 12, 10, 11)))

    def test_trocar_responsavel_apaga_no_antigo_e_cria_no_novo(self):
        ident = self.atividade()
        self.sync(ident)
        self.banco.atualizar_atividade(ident, colaborador_id=self.bia)
        self.sync(ident)
        self.assertEqual(self.falso.apagados, [("ana@falso.example", "ev1")])
        self.assertEqual([c[0] for c in self.falso.criados], ["ana@falso.example", "bia@falso.example"])
        self.assertEqual(self.banco.evento_da(ident)["colaborador_id"], self.bia)

    def test_voltar_para_a_fila_apaga_o_evento(self):
        ident = self.atividade()
        self.sync(ident)
        self.banco.atribuir(ident, None, "Ninguém disponível no horário")
        self.sync(ident)
        self.assertEqual(self.falso.apagados, [("ana@falso.example", "ev1")])
        self.assertIsNone(self.banco.evento_da(ident))

    def test_excluir_atividade_apaga_o_evento(self):
        ident = self.atividade()
        self.sync(ident)
        sincronizar_exclusao(self.banco, self.provedores, self.cofre, ident)
        self.assertEqual(self.falso.apagados, [("ana@falso.example", "ev1")])
        self.assertIsNone(self.banco.evento_da(ident))

    def test_concluir_mantem_o_evento(self):
        ident = self.atividade()
        self.sync(ident)
        self.banco.atualizar_atividade(ident, status="concluida")
        self.sync(ident)
        self.assertEqual((self.falso.apagados, self.falso.atualizados), ([], []))
        self.assertEqual(self.banco.evento_da(ident)["estado"], "ok")

    def test_falha_ao_criar_mantem_a_atribuicao_marca_pendente_e_tentar_de_novo_resolve(self):
        ident = self.atividade()
        self.falso.falhar_eventos = True
        self.sync(ident)
        self.assertEqual(self.banco.atividade(ident)["colaborador_id"], self.ana)
        self.assertEqual(self.banco.evento_da(ident)["estado"], "pendente")
        self.falso.falhar_eventos = False
        self.sync(ident)
        self.assertEqual(self.banco.evento_da(ident)["estado"], "ok")
        self.assertEqual(len(self.falso.criados), 1)

    def test_atividade_sem_hora_ou_sem_responsavel_nao_gera_evento(self):
        sem_hora = self.banco.criar_atividade(self.prosper["id"], "Dia", data="2026-12-10",
                                              colaborador_id=self.ana)
        sem_dono = self.banco.criar_atividade(self.prosper["id"], "Fila", data="2026-12-10", hora="10:00")
        self.sync(sem_hora)
        self.sync(sem_dono)
        self.assertEqual(self.falso.criados, [])

    def test_responsavel_sem_agenda_nao_gera_evento_nem_erro(self):
        sem = self.banco.criar_colaborador("Caio")
        ident = self.atividade(dono=sem)
        self.sync(ident)
        self.assertEqual(self.falso.criados, [])
        self.assertIsNone(self.banco.evento_da(ident))

    def test_desconectar_a_agenda_mantem_o_evento_ja_criado(self):
        ident = self.atividade()
        self.sync(ident)
        self.banco.remover_agenda(self.ana)
        self.sync(ident)
        self.assertEqual(self.falso.apagados, [])

    def test_autorizacao_revogada_pula_o_vendedor_marca_reconectar_e_nao_presume_livre(self):
        self.falso.reautorizar = {"ana@falso.example"}
        ident = self.banco.criar_atividade(self.prosper["id"], "Pedido", data="2026-12-10", hora="10:00")
        r = distribuir(self.banco, ident, ocupacao_da_agenda(self.banco, self.provedores, self.cofre),
                       lambda: AGORA, exigir_agenda=True)
        self.assertEqual(r.colaborador_id, self.bia)
        self.assertEqual(r.falhas, (self.ana,))
        self.assertEqual(self.banco.agenda_do(self.ana)["reconectar"], 1)

    def test_ocupada_na_agenda_externa_pula(self):
        self.falso.ocupados = {"ana@falso.example"}
        ident = self.banco.criar_atividade(self.prosper["id"], "Pedido", data="2026-12-10", hora="10:00")
        r = distribuir(self.banco, ident, ocupacao_da_agenda(self.banco, self.provedores, self.cofre),
                       lambda: AGORA, exigir_agenda=True)
        self.assertEqual((r.colaborador_id, r.falhas), (self.bia, ()))
        self.assertEqual(self.falso.consultas[0], ("ana@falso.example", DT(2026, 12, 10, 10), DT(2026, 12, 10, 11)))

    def test_vendedor_sem_agenda_conectada_fica_fora_do_rodizio(self):
        sem = self.banco.criar_colaborador("Caio")
        self.assertNotIn(sem, [u["id"] for u in self.banco.fila(exigir_agenda=True)])
        ident = self.banco.criar_atividade(self.prosper["id"], "Pedido", data="2026-12-10", hora="10:00")
        self.banco.remover_colaborador(self.ana)
        self.banco.remover_colaborador(self.bia)
        r = distribuir(self.banco, ident, ocupacao_da_agenda(self.banco, self.provedores, self.cofre),
                       lambda: AGORA, exigir_agenda=True)
        self.assertIsNone(r.colaborador_id)

    def test_erro_registrado_nao_tem_conteudo_de_compromisso(self):
        self.falso.falhas = {"ana@falso.example"}
        ident = self.banco.criar_atividade(self.prosper["id"], "Pedido sigiloso", data="2026-12-10", hora="10:00")
        distribuir(self.banco, ident, ocupacao_da_agenda(self.banco, self.provedores, self.cofre),
                   lambda: AGORA, exigir_agenda=True)
        erro = self.banco.agenda_do(self.ana)["ultimo_erro"]
        self.assertTrue(erro)
        self.assertNotIn("sigiloso", erro)

    def test_refresh_token_renovado_pelo_provedor_e_guardado(self):
        self.falso.rotacionar = "REFRESH-NOVO"
        ocupacao = ocupacao_da_agenda(self.banco, self.provedores, self.cofre)
        ocupacao({"id": self.ana}, DT(2026, 12, 10, 10), DT(2026, 12, 10, 11))
        self.assertEqual(self.banco.conexao_do(self.ana, self.cofre).refresh_token, "REFRESH-NOVO")
        self.assertEqual(self.banco.conexao_do(self.bia, self.cofre).refresh_token, "REFRESH")

    def test_consulta_que_volta_a_funcionar_limpa_o_erro(self):
        self.falso.falhas = {"ana@falso.example"}
        ocupacao = ocupacao_da_agenda(self.banco, self.provedores, self.cofre)
        usuario = {"id": self.ana}
        with self.assertRaises(Exception):
            ocupacao(usuario, DT(2026, 12, 10, 10), DT(2026, 12, 10, 11))
        self.falso.falhas = set()
        self.assertFalse(ocupacao(usuario, DT(2026, 12, 10, 10), DT(2026, 12, 10, 11)))
        self.assertEqual(self.banco.agenda_do(self.ana)["ultimo_erro"], "")


class Telas(BaseWeb):
    AGORA = AGORA

    def setUp(self):
        super().setUp()
        self.falso = ProvedorFalso()
        self.cofre = Cofre(Fernet.generate_key())
        self.app = criar_app(self.banco, b"segredo-de-teste", relogio=lambda: self.AGORA,
                             lancar=lambda f: f(), provedores={"falso": self.falso},
                             cofre=self.cofre)
        self.equipe = Navegador(self.app)
        self.equipe.entrar()
        self.visitante = Navegador(self.app, ip="10.0.0.2")
        self.ana = self.conectada("Ana")
        self.bia = self.conectada("Bia")
        self.endereco = "/pedido/" + self.prosper["token"]
        self.dados = {"titulo": "Preciso", "solicitante": "Carlos", "data": "2026-12-10", "hora": "10:00"}

    def conectada(self, nome):
        ident = self.banco.criar_colaborador(nome)
        self.banco.salvar_agenda(
            ident, Conexao("falso", f"{nome.lower()}@falso.example", "REFRESH", {}), self.cofre)
        return ident

    def ultima(self):
        return self.banco.atividades_entre("2026-01-01", "2030-12-31")[-1]

    def test_pedido_consulta_a_agenda_e_cria_o_evento_do_escolhido(self):
        self.falso.ocupados = {"ana@falso.example"}
        self.visitante.pedir(self.endereco, self.dados)
        self.assertEqual(self.ultima()["colaborador"], "Bia")
        self.assertEqual([c[0] for c in self.falso.consultas], ["ana@falso.example", "bia@falso.example"])
        self.assertEqual([c[0] for c in self.falso.criados], ["bia@falso.example"])

    def test_consulta_que_falha_aparece_como_motivo_no_painel(self):
        self.falso.falhas = {"ana@falso.example", "bia@falso.example"}
        self.visitante.pedir(self.endereco, self.dados)
        html = self.equipe.pedir("/?mes=2026-12")["html"]
        self.assertIn("não foi possível consultar a agenda", html)

    def test_tentar_de_novo_reenvia_para_a_agenda(self):
        self.falso.falhar_eventos = True
        self.visitante.pedir(self.endereco, self.dados)
        a = self.ultima()
        self.assertEqual(a["colaborador"], "Ana")
        pagina = self.equipe.pedir(f"/atividades/{a['id']}")["html"]
        self.assertIn("não enviada à agenda", pagina)
        self.falso.falhar_eventos = False
        r = self.equipe.enviar(f"/atividades/{a['id']}/agenda", {})
        self.assertEqual(r["status"], 303)
        self.assertEqual(self.banco.evento_da(a["id"])["estado"], "ok")

    def test_excluir_atividade_apaga_o_evento(self):
        self.visitante.pedir(self.endereco, self.dados)
        a = self.ultima()
        self.equipe.enviar(f"/atividades/{a['id']}/excluir", {})
        self.assertEqual(self.falso.apagados, [("ana@falso.example", "ev1")])

    def editar(self, ident, dono, **extra):
        return self.equipe.enviar(f"/atividades/{ident}", {
            "cliente_id": self.prosper["id"], "titulo": "Reunião", "data": "2026-12-10",
            "hora": "10:00", "duracao_min": "60", "colaborador_id": dono, "status": "pendente", **extra})

    def test_troca_manual_para_quem_esta_ocupado_na_agenda_pede_confirmacao(self):
        self.visitante.pedir(self.endereco, self.dados)
        a = self.ultima()
        self.falso.ocupados = {"bia@falso.example"}
        r = self.editar(a["id"], self.bia)
        self.assertEqual(r["status"], 409)
        self.assertEqual(self.banco.atividade(a["id"])["colaborador_id"], self.ana)
        self.assertEqual(self.editar(a["id"], self.bia, confirmar="1")["status"], 303)

    def test_troca_manual_com_agenda_fora_do_ar_pede_confirmacao_em_vez_de_presumir_livre(self):
        self.visitante.pedir(self.endereco, self.dados)
        a = self.ultima()
        self.falso.falhas = {"bia@falso.example"}
        r = self.editar(a["id"], self.bia)
        self.assertEqual(r["status"], 409)
        self.assertIn("Não foi possível conferir a agenda", r["html"])

    def test_editar_sem_mudar_responsavel_nem_horario_nao_consulta_a_agenda(self):
        self.visitante.pedir(self.endereco, self.dados)
        a = self.ultima()
        antes = len(self.falso.consultas)
        self.assertEqual(self.editar(a["id"], self.ana, titulo="Novo título")["status"], 303)
        self.assertEqual(len(self.falso.consultas), antes)
        self.assertEqual(self.falso.atualizados[-1][2].titulo, "Prosper Capital: Novo título")

    def test_equipe_mostra_agenda_conectada_e_reconectar(self):
        self.banco.marcar_agenda(self.bia, reconectar=True, erro="revogada")
        html = self.equipe.pedir("/equipe")["html"]
        self.assertIn("agenda conectada", html)
        self.assertIn("reconectar a agenda", html)


if __name__ == "__main__":
    unittest.main()
