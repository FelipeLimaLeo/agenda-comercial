import datetime
import unittest

from calendario.regras import (CONFIG_PADRAO, ErroValidacao, dentro_do_expediente,
                               intervalo, validar_hora)
from calendario.web import criar_app
from tests.test_banco import Base
from tests.test_web import EMAIL, SENHA, BaseWeb, Navegador

DT = datetime.datetime


class Regras(unittest.TestCase):
    def test_aceita_minutos_de_15_em_15_e_recusa_10h07(self):
        self.assertEqual(validar_hora("09:00"), "09:00")
        self.assertEqual(validar_hora("17:45"), "17:45")
        self.assertIsNone(validar_hora(""))
        for ruim in ["10:07", "9:00", "24:00", "10:60", "abc", "10:00:00"]:
            with self.assertRaises(ErroValidacao, msg=ruim):
                validar_hora(ruim)

    def test_intervalo_soma_a_duracao_e_sem_hora_nao_tem_intervalo(self):
        self.assertEqual(intervalo("2026-12-10", "17:30", 60),
                         (DT(2026, 12, 10, 17, 30), DT(2026, 12, 10, 18, 30)))
        self.assertIsNone(intervalo("2026-12-10", None, 60))

    def test_expediente(self):
        def cabe(dia, hora, minutos=60):
            ini, fim = intervalo(dia, hora, minutos)
            return dentro_do_expediente(ini, fim, CONFIG_PADRAO)

        self.assertTrue(cabe("2026-12-10", "09:00"))
        self.assertTrue(cabe("2026-12-10", "17:00"))          # termina às 18h em ponto
        self.assertFalse(cabe("2026-12-10", "17:30"))         # termina 18h30
        self.assertFalse(cabe("2026-12-10", "08:45"))
        self.assertFalse(cabe("2026-12-12", "10:00"))         # sábado
        self.assertFalse(cabe("2026-12-10", "17:00", 600))    # atravessa a meia-noite


class Configuracao(Base):
    def test_padroes(self):
        self.assertEqual(self.banco.config(), CONFIG_PADRAO)

    def test_definir_e_ler(self):
        self.banco.definir_config(expediente_fim="17:00", duracao_padrao="30")
        c = self.banco.config()
        self.assertEqual((c["expediente_fim"], c["duracao_padrao"], c["expediente_inicio"]),
                         ("17:00", "30", "09:00"))

    def test_recusa_valores_invalidos(self):
        for ruim in [{"expediente_fim": "25:00"}, {"duracao_padrao": "20"},
                     {"duracao_padrao": "500"}, {"dias_uteis": "8"}, {"dias_uteis": ""},
                     {"expediente_inicio": "19:00"}, {"inexistente": "x"}]:
            with self.assertRaises(ErroValidacao, msg=ruim):
                self.banco.definir_config(**ruim)


class AtividadeComHora(Base):
    def criar(self, **extra):
        return self.banco.criar_atividade(self.prosper["id"], "Reunião", **extra)

    def test_duracao_padrao_vem_da_configuracao(self):
        self.banco.definir_config(duracao_padrao="45")
        ident = self.criar(data="2026-12-10", hora="10:00")
        a = self.banco.atividade(ident)
        self.assertEqual((a["hora"], a["duracao_min"]), ("10:00", 45))

    def test_duracao_explicita(self):
        ident = self.criar(data="2026-12-10", hora="10:00", duracao_min=30)
        self.assertEqual(self.banco.atividade(ident)["duracao_min"], 30)

    def test_recusa_hora_sem_data_hora_ruim_e_duracao_ruim(self):
        for extra in [{"hora": "10:00"}, {"data": "2026-12-10", "hora": "10:07"},
                      {"data": "2026-12-10", "hora": "10:00", "duracao_min": 20},
                      {"data": "2026-12-10", "hora": "10:00", "duracao_min": 0}]:
            with self.assertRaises(ErroValidacao, msg=extra):
                self.criar(**extra)

    def test_atividade_sem_hora_continua_valida(self):
        a = self.banco.atividade(self.criar(data="2026-12-10"))
        self.assertIsNone(a["hora"])

    def test_tirar_a_data_limpa_a_hora_e_recusa(self):
        ident = self.criar(data="2026-12-10", hora="10:00")
        with self.assertRaises(ErroValidacao):
            self.banco.atualizar_atividade(ident, data=None)


class Telas(BaseWeb):
    AGORA = DT(2026, 12, 1, 12, 0)

    def setUp(self):
        super().setUp()
        self.app = criar_app(self.banco, b"segredo-de-teste", relogio=lambda: self.AGORA,
                             lancar=lambda f: f())
        self.equipe = Navegador(self.app)
        self.equipe.entrar()
        self.visitante = Navegador(self.app, ip="10.0.0.2")
        self.endereco = "/pedido/" + self.prosper["token"]
        self.dados = {"titulo": "Preciso", "solicitante": "Carlos",
                      "data": "2026-12-10", "hora": "10:00"}

    def test_formulario_publico_pede_data_e_hora(self):
        html = self.visitante.pedir(self.endereco)["html"]
        self.assertIn('name="data"', html)
        self.assertIn('name="hora"', html)
        self.assertIn('step="900"', html)

    def test_exige_data_e_hora(self):
        for faltando in ["data", "hora"]:
            dados = {k: v for k, v in self.dados.items() if k != faltando}
            r = self.visitante.pedir(self.endereco, dados)
            self.assertEqual(r["status"], 400, faltando)
        self.assertEqual(self.banco.aguardando(), [])

    def test_recusa_horario_no_passado_e_aceita_futuro(self):
        r = self.visitante.pedir(self.endereco, {**self.dados, "data": "2026-12-01", "hora": "11:45"})
        self.assertEqual(r["status"], 400)
        self.assertIn("Escolha um horário futuro.", r["html"])
        r = self.visitante.pedir(self.endereco, {**self.dados, "data": "2026-12-01", "hora": "12:15"})
        self.assertEqual(r["status"], 303)
        (a,) = self.banco.aguardando()
        self.assertEqual((a["data"], a["hora"]), ("2026-12-01", "12:15"))

    def test_hora_aparece_no_cartao_do_calendario(self):
        self.visitante.pedir(self.endereco, self.dados)
        html = self.equipe.pedir("/?mes=2026-12")["html"]
        self.assertIn("10:00", html)

    def test_gestor_cria_atividade_com_hora_e_duracao(self):
        self.equipe.enviar("/atividades/nova", {
            "cliente_id": self.prosper["id"], "titulo": "Visita", "data": "2026-12-11",
            "hora": "14:30", "duracao_min": "90", "colaborador_id": ""})
        a = self.banco.atividades_entre("2026-12-11", "2026-12-11")[0]
        self.assertEqual((a["hora"], a["duracao_min"]), ("14:30", 90))

    def test_configuracoes_so_para_gestor(self):
        self.equipe.enviar("/configuracoes", {
            "expediente_inicio": "08:00", "expediente_fim": "17:00", "dia": ["1", "2"],
            "duracao_padrao": "30"})
        c = self.banco.config()
        self.assertEqual((c["expediente_inicio"], c["expediente_fim"], c["dias_uteis"],
                          c["duracao_padrao"]), ("08:00", "17:00", "1,2", "30"))
        self.banco.criar_usuario("Vera", "vera@teste.local", "vendedor", "senha-vend-1")
        vera = Navegador(self.app, ip="10.0.0.40")
        vera.entrar("senha-vend-1", "vera@teste.local")
        self.assertEqual(vera.pedir("/configuracoes")["status"], 403)

    def test_configuracao_invalida_mostra_erro(self):
        r = self.equipe.enviar("/configuracoes", {
            "expediente_inicio": "19:00", "expediente_fim": "17:00", "dia": ["1"],
            "duracao_padrao": "30"})
        self.assertEqual(r["status"], 400)


if __name__ == "__main__":
    unittest.main()
