import datetime
import unittest

from calendario.regras import ErroValidacao
from tests.test_banco import Base
from tests.test_web import BaseWeb, Navegador

DT = datetime.datetime


class Ocupacao(Base):
    def setUp(self):
        super().setUp()
        self.ana = self.banco.criar_colaborador("Ana")
        self.bia = self.banco.criar_colaborador("Bia")

    def atividade(self, dono=None, dia="2026-12-10", hora="10:00", minutos=60, **extra):
        return self.banco.criar_atividade(
            self.prosper["id"], "Reunião", data=dia, hora=hora, duracao_min=minutos,
            colaborador_id=self.ana if dono is None else dono, **extra)

    def ocupado(self, ini, fim, dono=None, **extra):
        return self.banco.ocupado_no_sistema(self.ana if dono is None else dono, ini, fim, **extra)

    def test_sobreposicao_conflita_e_encostar_nao(self):
        self.atividade()                                            # 10:00 a 11:00
        self.assertTrue(self.ocupado(DT(2026, 12, 10, 10, 30), DT(2026, 12, 10, 11, 30)))
        self.assertTrue(self.ocupado(DT(2026, 12, 10, 9, 0), DT(2026, 12, 10, 12, 0)))
        self.assertFalse(self.ocupado(DT(2026, 12, 10, 11, 0), DT(2026, 12, 10, 12, 0)))
        self.assertFalse(self.ocupado(DT(2026, 12, 10, 9, 0), DT(2026, 12, 10, 10, 0)))

    def test_atividade_de_outra_pessoa_nao_ocupa(self):
        self.atividade(dono=self.bia)
        self.assertFalse(self.ocupado(DT(2026, 12, 10, 10, 0), DT(2026, 12, 10, 11, 0)))

    def test_concluida_nao_ocupa(self):
        ident = self.atividade()
        self.banco.atualizar_atividade(ident, status="concluida")
        self.assertFalse(self.ocupado(DT(2026, 12, 10, 10, 0), DT(2026, 12, 10, 11, 0)))

    def test_em_andamento_ocupa(self):
        ident = self.atividade()
        self.banco.atualizar_atividade(ident, status="andamento")
        self.assertTrue(self.ocupado(DT(2026, 12, 10, 10, 0), DT(2026, 12, 10, 11, 0)))

    def test_sem_hora_nao_ocupa(self):
        self.banco.criar_atividade(self.prosper["id"], "Dia", data="2026-12-10",
                                   colaborador_id=self.ana)
        self.assertFalse(self.ocupado(DT(2026, 12, 10, 0, 0), DT(2026, 12, 10, 23, 59)))

    def test_ignorar_atividade_permite_editar_a_propria(self):
        ident = self.atividade()
        self.assertFalse(self.ocupado(DT(2026, 12, 10, 10, 0), DT(2026, 12, 10, 11, 0),
                                      ignorar_atividade=ident))

    def test_atividade_que_atravessa_a_meia_noite_ocupa_o_dia_seguinte(self):
        self.atividade(dia="2026-12-10", hora="23:00", minutos=120)
        self.assertTrue(self.ocupado(DT(2026, 12, 11, 0, 15), DT(2026, 12, 11, 0, 45)))
        self.assertFalse(self.ocupado(DT(2026, 12, 11, 1, 0), DT(2026, 12, 11, 2, 0)))

    def test_bloqueio_ocupa_so_quem_o_criou(self):
        self.banco.criar_bloqueio(self.ana, DT(2026, 12, 10, 14, 0), DT(2026, 12, 10, 16, 0), "Médico")
        self.assertTrue(self.ocupado(DT(2026, 12, 10, 15, 0), DT(2026, 12, 10, 15, 30)))
        self.assertFalse(self.ocupado(DT(2026, 12, 10, 16, 0), DT(2026, 12, 10, 17, 0)))
        self.assertFalse(self.ocupado(DT(2026, 12, 10, 15, 0), DT(2026, 12, 10, 15, 30), dono=self.bia))

    def test_bloqueio_de_varios_dias(self):
        self.banco.criar_bloqueio(self.ana, DT(2026, 12, 14, 0, 0), DT(2026, 12, 19, 0, 0), "Férias")
        self.assertTrue(self.ocupado(DT(2026, 12, 16, 10, 0), DT(2026, 12, 16, 11, 0)))

    def test_bloqueio_recusa_fim_antes_do_inicio_e_pessoa_inexistente(self):
        with self.assertRaises(ErroValidacao):
            self.banco.criar_bloqueio(self.ana, DT(2026, 12, 10, 16, 0), DT(2026, 12, 10, 14, 0))
        with self.assertRaises(ErroValidacao):
            self.banco.criar_bloqueio(999, DT(2026, 12, 10, 14, 0), DT(2026, 12, 10, 16, 0))

    def test_listar_e_excluir_bloqueios(self):
        a = self.banco.criar_bloqueio(self.ana, DT(2026, 12, 10, 14, 0), DT(2026, 12, 10, 16, 0))
        self.banco.criar_bloqueio(self.ana, DT(2026, 12, 9, 14, 0), DT(2026, 12, 9, 16, 0))
        lista = self.banco.bloqueios_do(self.ana)
        self.assertEqual([b["inicio"] for b in lista], ["2026-12-09T14:00", "2026-12-10T14:00"])
        self.banco.excluir_bloqueio(a)
        self.assertEqual(len(self.banco.bloqueios_do(self.ana)), 1)


class Telas(BaseWeb):
    def setUp(self):
        super().setUp()
        self.vera = self.banco.criar_usuario("Vera", "vera@teste.local", "vendedor", "senha-vend-1")
        self.caio = self.banco.criar_usuario("Caio", "caio@teste.local", "vendedor", "senha-vend-1")
        self.nav_vera = Navegador(self.app, ip="10.0.0.50")
        self.nav_vera.entrar("senha-vend-1", "vera@teste.local")
        self.dados = {"data_inicio": "2030-01-07", "hora_inicio": "14:00",
                      "data_fim": "2030-01-07", "hora_fim": "16:00", "motivo": "Médico"}

    def test_vendedor_cria_bloqueio_para_si(self):
        r = self.nav_vera.enviar("/bloqueios", self.dados, pagina="/bloqueios")
        self.assertEqual(r["status"], 303)
        (b,) = self.banco.bloqueios_do(self.vera)
        self.assertEqual((b["inicio"], b["fim"], b["motivo"]),
                         ("2030-01-07T14:00", "2030-01-07T16:00", "Médico"))

    def test_vendedor_nao_cria_para_outra_pessoa(self):
        r = self.nav_vera.enviar("/bloqueios", {**self.dados, "colaborador_id": self.caio},
                                 pagina="/bloqueios")
        self.assertEqual(r["status"], 403)
        self.assertEqual(self.banco.bloqueios_do(self.caio), [])

    def test_gestor_cria_para_qualquer_pessoa(self):
        self.equipe.enviar("/bloqueios", {**self.dados, "colaborador_id": self.caio},
                           pagina="/bloqueios")
        self.assertEqual(len(self.banco.bloqueios_do(self.caio)), 1)

    def test_vendedor_nao_exclui_bloqueio_de_outro(self):
        ident = self.banco.criar_bloqueio(self.caio, datetime.datetime(2030, 1, 7, 14),
                                          datetime.datetime(2030, 1, 7, 16))
        r = self.nav_vera.enviar(f"/bloqueios/{ident}/excluir", {}, pagina="/bloqueios")
        self.assertEqual(r["status"], 404)
        self.assertEqual(len(self.banco.bloqueios_do(self.caio)), 1)
        self.nav_vera.enviar(f"/bloqueios/{self.banco.criar_bloqueio(self.vera, datetime.datetime(2030, 1, 8, 9), datetime.datetime(2030, 1, 8, 10))}/excluir", {}, pagina="/bloqueios")
        self.assertEqual(self.banco.bloqueios_do(self.vera), [])

    def test_fim_antes_do_inicio_mostra_erro(self):
        r = self.nav_vera.enviar("/bloqueios", {**self.dados, "hora_fim": "13:00"},
                                 pagina="/bloqueios")
        self.assertEqual(r["status"], 400)
        self.assertIn("terminar depois", r["html"])

    def test_pagina_lista_so_os_proprios_e_aparece_no_menu(self):
        self.banco.criar_bloqueio(self.vera, datetime.datetime(2030, 1, 7, 14),
                                  datetime.datetime(2030, 1, 7, 16), "Dela")
        self.banco.criar_bloqueio(self.caio, datetime.datetime(2030, 1, 7, 14),
                                  datetime.datetime(2030, 1, 7, 16), "Dele")
        html = self.nav_vera.pedir("/bloqueios")["html"]
        self.assertIn("Dela", html)
        self.assertNotIn("Dele", html)
        self.assertIn('href="/bloqueios"', html)


if __name__ == "__main__":
    unittest.main()
