import datetime
import threading
import unittest

from calendario.rodizio import ConsultaFalhou, distribuir
from tests.test_banco import Base

DT = datetime.datetime
AGORA = DT(2026, 12, 1, 12, 0)


def relogio():
    return AGORA


def nunca_ocupado(usuario, inicio, fim):
    return False


class Rodizio(Base):
    def setUp(self):
        super().setUp()
        self.ana = self.banco.criar_colaborador("Ana")
        self.bia = self.banco.criar_colaborador("Bia")
        self.caio = self.banco.criar_colaborador("Caio")

    def pedido(self, dia="2026-12-10", hora="10:00", minutos=60):
        return self.banco.criar_atividade(self.prosper["id"], "Reunião", data=dia, hora=hora,
                                          duracao_min=minutos)

    def distribuir(self, ident, agenda=nunca_ocupado, **extra):
        return distribuir(self.banco, ident, agenda, relogio, **extra)

    def ordem(self):
        return [u["id"] for u in self.banco.fila()]

    def test_primeiro_livre_recebe_e_vai_para_o_fim_da_fila(self):
        ident = self.pedido()
        r = self.distribuir(ident)
        self.assertEqual((r.colaborador_id, r.motivo, r.falhas), (self.ana, "", ()))
        self.assertEqual(self.banco.atividade(ident)["colaborador_id"], self.ana)
        self.assertEqual(self.ordem(), [self.bia, self.caio, self.ana])

    def test_pulado_por_ocupado_mantem_a_vez_no_proximo_pedido(self):
        ocupada_ana = lambda u, i, f: u["id"] == self.ana
        r1 = self.distribuir(self.pedido(hora="10:00"), ocupada_ana)
        self.assertEqual(r1.colaborador_id, self.bia)
        self.assertEqual(self.ordem(), [self.ana, self.caio, self.bia])
        r2 = self.distribuir(self.pedido(hora="15:00"))
        self.assertEqual(r2.colaborador_id, self.ana)

    def test_consulta_que_falha_pula_e_nunca_presume_livre(self):
        def agenda(usuario, inicio, fim):
            if usuario["id"] == self.ana:
                raise ConsultaFalhou("fora do ar")
            return False
        r = self.distribuir(self.pedido(), agenda)
        self.assertEqual((r.colaborador_id, r.falhas), (self.bia, (self.ana,)))
        self.assertEqual(self.ordem()[0], self.ana)

    def test_so_falhas_deixa_em_espera_e_diz_por_que(self):
        def agenda(usuario, inicio, fim):
            raise ConsultaFalhou("fora do ar")
        ident = self.pedido()
        r = self.distribuir(ident, agenda)
        self.assertIsNone(r.colaborador_id)
        self.assertEqual(set(r.falhas), {self.ana, self.bia, self.caio})
        self.assertIn("consultar a agenda", self.banco.atividade(ident)["motivo_espera"])

    def test_ninguem_livre_deixa_em_espera_com_motivo(self):
        ident = self.pedido()
        r = self.distribuir(ident, lambda u, i, f: True)
        self.assertIsNone(r.colaborador_id)
        a = self.banco.atividade(ident)
        self.assertEqual(a["motivo_espera"], "Ninguém disponível no horário")
        self.assertEqual([x["id"] for x in self.banco.aguardando()], [ident])
        self.assertEqual(self.ordem(), [self.ana, self.bia, self.caio])

    def test_ocupacao_no_proprio_sistema_pula_sem_consultar_a_agenda(self):
        self.banco.criar_atividade(self.prosper["id"], "Já marcada", data="2026-12-10",
                                   hora="10:00", colaborador_id=self.ana)
        consultados = []
        def agenda(usuario, inicio, fim):
            consultados.append(usuario["id"])
            return False
        r = self.distribuir(self.pedido(hora="10:30"), agenda)
        self.assertEqual(r.colaborador_id, self.bia)
        self.assertNotIn(self.ana, consultados)

    def test_bloqueio_pula_a_pessoa(self):
        self.banco.criar_bloqueio(self.ana, DT(2026, 12, 10, 9), DT(2026, 12, 10, 12))
        self.assertEqual(self.distribuir(self.pedido()).colaborador_id, self.bia)

    def test_17h30_com_60_min_vai_para_o_gestor(self):
        ident = self.pedido(hora="17:30")
        r = self.distribuir(ident)
        self.assertEqual((r.colaborador_id, r.motivo), (None, "Fora do expediente"))
        self.assertEqual(self.banco.atividade(ident)["motivo_espera"], "Fora do expediente")

    def test_sabado_e_fora_do_expediente(self):
        self.assertEqual(self.distribuir(self.pedido(dia="2026-12-12")).motivo,
                         "Fora do expediente")

    def test_respeita_o_expediente_configurado(self):
        self.banco.definir_config(expediente_fim="17:00")
        self.assertEqual(self.distribuir(self.pedido(hora="16:30")).motivo, "Fora do expediente")

    def test_horario_que_ja_passou_nao_distribui(self):
        r = self.distribuir(self.pedido(dia="2026-12-01", hora="11:00"))
        self.assertEqual((r.colaborador_id, r.motivo), (None, "Horário que já passou"))

    def test_sem_data_e_hora_nao_distribui(self):
        ident = self.banco.criar_atividade(self.prosper["id"], "Sem hora", data="2026-12-10")
        self.assertEqual(self.distribuir(ident).motivo, "Sem data e horário definidos")

    def test_gestor_fora_do_rodizio_nunca_recebe(self):
        for u in self.banco.colaboradores():
            self.banco.remover_colaborador(u["id"])
        self.banco.criar_usuario("Gil", "gil@x.com", "gestor", "senha-longa-1",
                                 participa_rodizio=False)
        self.assertIsNone(self.distribuir(self.pedido()).colaborador_id)

    def test_atividade_que_ja_tem_responsavel_nao_muda(self):
        ident = self.banco.criar_atividade(self.prosper["id"], "X", data="2026-12-10",
                                           hora="10:00", colaborador_id=self.caio)
        r = self.distribuir(ident)
        self.assertEqual(r.colaborador_id, self.caio)
        self.assertEqual(self.ordem(), [self.ana, self.bia, self.caio])

    def test_atividade_inexistente_nao_quebra(self):
        self.assertIsNone(self.distribuir(999).colaborador_id)

    def test_dois_pedidos_simultaneos_no_mesmo_horario_vao_a_vendedores_distintos(self):
        self.banco.remover_colaborador(self.caio)
        a1, a2 = self.pedido(), self.pedido()
        largada = threading.Barrier(2)
        def lenta(usuario, inicio, fim):
            return False
        def correr(ident):
            largada.wait()
            self.distribuir(ident, lenta)
        threads = [threading.Thread(target=correr, args=(i,)) for i in (a1, a2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        donos = {self.banco.atividade(a1)["colaborador_id"], self.banco.atividade(a2)["colaborador_id"]}
        self.assertEqual(donos, {self.ana, self.bia})

    def test_com_um_so_vendedor_so_um_dos_dois_pedidos_e_atribuido(self):
        self.banco.remover_colaborador(self.bia)
        self.banco.remover_colaborador(self.caio)
        a1, a2 = self.pedido(), self.pedido()
        threads = [threading.Thread(target=self.distribuir, args=(i,)) for i in (a1, a2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        donos = [self.banco.atividade(a1)["colaborador_id"], self.banco.atividade(a2)["colaborador_id"]]
        self.assertEqual(sorted(donos, key=lambda d: d is None), [self.ana, None])


if __name__ == "__main__":
    unittest.main()
